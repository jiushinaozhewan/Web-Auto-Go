use tauri::Manager;
use tauri_plugin_shell::{process::CommandEvent, ShellExt};

fn append_log(app_data_dir: &Option<std::path::PathBuf>, file_name: &str, line: &str) {
    use std::io::Write;

    let Some(dir) = app_data_dir else { return };
    let path = dir.join(file_name);
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(f, "{line}");
    }
}

fn now_ts() -> String {
    use std::time::{SystemTime, UNIX_EPOCH};
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    secs.to_string()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(
            tauri_plugin_log::Builder::default()
                .level(log::LevelFilter::Info)
                .build(),
        )
        .plugin(tauri_plugin_shell::init())
        .setup(|app| {
            // 诊断标记文件
            let app_data_dir = app.path().app_data_dir().ok();
            if let Some(dir) = &app_data_dir {
                let _ = std::fs::create_dir_all(dir);
                let _ = std::fs::write(
                    dir.join("setup.marker"),
                    format!(
                        "setup entered\nstarted_at={}\napp={}\nversion={}\n",
                        now_ts(),
                        app.package_info().name,
                        app.package_info().version
                    ),
                );
            }
            append_log(
                &app_data_dir,
                "desktop.startup.log",
                &format!("[{}] setup entered", now_ts()),
            );

            // 端口占用提示（不阻断启动）
            if std::net::TcpListener::bind("127.0.0.1:8000").is_err() {
                log::warn!(
                    "检测到 127.0.0.1:8000 可能已被占用：若桌面端接口异常，请先关闭旧的 auto-login-backend.exe。"
                );
                append_log(
                    &app_data_dir,
                    "desktop.startup.log",
                    &format!("[{}] warn: port 8000 may be in use", now_ts()),
                );
            }

            // 启动后端 sidecar
            let cors_regex =
                r"^((tauri|https?)://(localhost|127\.0\.0\.1|tauri\.localhost)(:\d+)?)$";

            let shell = app.shell();
            // 说明：tauri-plugin-shell 的 `sidecar()` 默认只会从“当前 exe 同级目录”找二进制。
            // Windows 安装包有时会把外部二进制放在 resources 目录下，因此这里做多路径兜底。
            let exe_dir = std::env::current_exe()
                .ok()
                .and_then(|p| p.parent().map(|d| d.to_path_buf()));
            let res_dir = app.path().resource_dir().ok();

            let mut candidates: Vec<std::path::PathBuf> = vec![];
            for dir in [exe_dir.clone(), res_dir.clone()] {
                if let Some(d) = dir {
                    candidates.push(d.join("auto-login-backend.exe"));
                    candidates.push(d.join("resources").join("auto-login-backend.exe"));
                    candidates.push(d.join("resources").join("binaries").join("auto-login-backend.exe"));
                    candidates.push(d.join("binaries").join("auto-login-backend.exe"));
                    candidates.push(d.join("auto-login-backend-x86_64-pc-windows-msvc.exe"));
                    candidates.push(d.join("resources").join("auto-login-backend-x86_64-pc-windows-msvc.exe"));
                    candidates.push(d.join("resources").join("binaries").join("auto-login-backend-x86_64-pc-windows-msvc.exe"));
                    candidates.push(d.join("binaries").join("auto-login-backend-x86_64-pc-windows-msvc.exe"));
                }
            }

            let sidecar_path = candidates.into_iter().find(|p| p.is_file());
            match sidecar_path {
                Some(sidecar_path) => {
                    append_log(
                        &app_data_dir,
                        "desktop.startup.log",
                        &format!("[{}] sidecar path: {}", now_ts(), sidecar_path.display()),
                    );

                    let command = shell
                        .command(&sidecar_path)
                        .env("BACKEND_HOST", "127.0.0.1")
                        .env("BACKEND_PORT", "8000")
                        // 关键：显式覆盖 CORS 正则，避免用户/机器环境变量导致桌面端偶发 Network Error。
                        .env("BACKEND_CORS_ORIGIN_REGEX", cors_regex);

                    match command.spawn() {
                        Ok((mut rx, child)) => {
                            log::info!(
                                "Backend sidecar started successfully, pid: {:?}",
                                child.pid()
                            );
                            append_log(
                                &app_data_dir,
                                "desktop.startup.log",
                                &format!("[{}] sidecar started pid={}", now_ts(), child.pid()),
                            );

                            // 把后端 stdout/stderr 转发到 Tauri 日志，并落一份到应用数据目录，便于安装版排查。
                            let backend_log_path = app_data_dir
                                .clone()
                                .map(|dir| dir.join("backend.console.log"));

                            tauri::async_runtime::spawn(async move {
                                use std::io::Write;

                                let mut file = backend_log_path.and_then(|p| {
                                    std::fs::OpenOptions::new()
                                        .create(true)
                                        .append(true)
                                        .open(p)
                                        .ok()
                                });

                                while let Some(event) = rx.recv().await {
                                    match event {
                                        CommandEvent::Stdout(line) => {
                                            let text = String::from_utf8_lossy(&line);
                                            log::info!(target: "backend", "{}", text.trim_end());
                                            if let Some(f) = file.as_mut() {
                                                let _ = writeln!(f, "[stdout] {}", text.trim_end());
                                            }
                                        }
                                        CommandEvent::Stderr(line) => {
                                            let text = String::from_utf8_lossy(&line);
                                            log::warn!(target: "backend", "{}", text.trim_end());
                                            if let Some(f) = file.as_mut() {
                                                let _ = writeln!(f, "[stderr] {}", text.trim_end());
                                            }
                                        }
                                        CommandEvent::Error(err) => {
                                            log::error!(target: "backend", "{}", err);
                                            if let Some(f) = file.as_mut() {
                                                let _ = writeln!(f, "[error] {}", err);
                                            }
                                        }
                                        CommandEvent::Terminated(payload) => {
                                            log::warn!(
                                                target: "backend",
                                                "terminated: code={:?}, signal={:?}",
                                                payload.code,
                                                payload.signal
                                            );
                                            if let Some(f) = file.as_mut() {
                                                let _ = writeln!(
                                                    f,
                                                    "[terminated] code={:?}, signal={:?}",
                                                    payload.code,
                                                    payload.signal
                                                );
                                            }
                                        }
                                        _ => {}
                                    }
                                }
                            });

                            // 将 child 存储到 app state 中，防止进程被意外终止
                            app.manage(BackendProcess(std::sync::Mutex::new(Some(child))));
                        }
                        Err(e) => {
                            log::error!("Failed to spawn backend sidecar: {}", e);
                            append_log(
                                &app_data_dir,
                                "desktop.startup.log",
                                &format!("[{}] ERROR spawn sidecar: {}", now_ts(), e),
                            );
                        }
                    }
                }
                None => {
                    let exe_dir_str = exe_dir
                        .as_ref()
                        .map(|d| d.display().to_string())
                        .unwrap_or_else(|| "<unknown>".into());
                    let res_dir_str = res_dir
                        .as_ref()
                        .map(|d| d.display().to_string())
                        .unwrap_or_else(|| "<unknown>".into());

                    let msg = format!(
                        "未找到后端二进制：请确认安装目录包含 auto-login-backend.exe（或在 resources/binaries 下）。exe_dir={exe_dir_str} res_dir={res_dir_str}"
                    );
                    log::error!("{msg}");
                    append_log(&app_data_dir, "desktop.startup.log", &format!("[{}] ERROR {msg}", now_ts()));
                }
            }

            // 窗口创建兜底
            if app.webview_windows().is_empty() {
                if let Some(window_cfg) = app.config().app.windows.get(0) {
                    tauri::WebviewWindowBuilder::from_config(app.handle(), window_cfg)?
                        .build()?;
                } else {
                    tauri::WebviewWindowBuilder::new(
                        app.handle(),
                        "main",
                        tauri::WebviewUrl::App("index.html".into()),
                    )
                    .title("Web Auto Go")
                    .inner_size(1400.0, 900.0)
                    .maximized(true)
                    .build()?;
                }
            }

            let app_handle = app.handle().clone();
            tauri::async_runtime::spawn(async move {
                log::info!(
                    "Application started: name={}, version={}",
                    app_handle.package_info().name,
                    app_handle.package_info().version
                );
            });
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

// 用于存储后端进程的结构体
struct BackendProcess(std::sync::Mutex<Option<tauri_plugin_shell::process::CommandChild>>);

impl Drop for BackendProcess {
    fn drop(&mut self) {
        // 尽量避免残留后台进程占用端口（尤其是 8000）或锁住构建输出文件。
        if let Ok(mut guard) = self.0.lock() {
            if let Some(child) = guard.take() {
                let _ = child.kill();
            }
        }
    }
}

