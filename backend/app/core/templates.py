"""网站模板配置"""

SITE_TEMPLATES = {
    "anyrouter-github": {
        "name": "AnyRouter (GitHub登录)",
        "url": "https://anyrouter.top/login",
        "login_method": "github",
        "credentials_fields": [
            {"key": "github_username", "label": "GitHub用户名", "type": "text"},
            {"key": "github_password", "label": "GitHub密码", "type": "password"}
        ],
        "actions": [
            {"type": "navigate", "url": "https://anyrouter.top/login", "timeout": 30000},
            {"type": "click", "selector": "button[aria-label='close']", "optional": True},
            # 页面渲染/弹窗关闭后按钮可能延迟出现，先显式等待再点击更稳
            {"type": "wait", "condition": "selector", "selector": "button:has-text('Sign in with GitHub')", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Sign in with GitHub')", "timeout": 20000},
            {"type": "wait", "condition": "networkidle"}
        ]
    },
    "anyrouter-email": {
        "name": "AnyRouter (邮箱登录)",
        "url": "https://anyrouter.top/login",
        "login_method": "email",
        "credentials_fields": [
            {"key": "email", "label": "邮箱", "type": "email"},
            {"key": "password", "label": "密码", "type": "password"}
        ],
        "actions": [
            {"type": "navigate", "url": "https://anyrouter.top/login", "timeout": 30000},
            {"type": "click", "selector": "button[aria-label='close']", "optional": True},
            {"type": "wait", "condition": "selector", "selector": "button:has-text('Sign in with Email')", "timeout": 20000},
            {"type": "click", "selector": "button:has-text('Sign in with Email')", "timeout": 20000},
            {"type": "fill", "selector": "input[placeholder*='username or email']", "value": "${email}"},
            {"type": "fill", "selector": "input[placeholder*='password']", "value": "${password}"},
            {"type": "click", "selector": "button:has-text('Continue')", "timeout": 20000},
            {"type": "wait", "condition": "networkidle"}
        ]
    },
    "agentrouter-linuxdo": {
        "name": "AgentRouter (LinuxDo登录)",
        "url": "https://agentrouter.org/login",
        "login_method": "linuxdo",
        "credentials_fields": [
            {"key": "username", "label": "LinuxDo用户名", "type": "text"},
            {"key": "password", "label": "LinuxDo密码", "type": "password"}
        ],
        "actions": [
            {"type": "navigate", "url": "https://agentrouter.org/login"},
            {"type": "click", "selector": "button:has-text('使用 LinuxDo 登录')", "timeout": 20000},
            {"type": "wait", "duration": 2000},
            {"type": "fill", "selector": "input[name='username']", "value": "${username}"},
            {"type": "fill", "selector": "input[name='password']", "value": "${password}"},
            {"type": "click", "selector": "button[type='submit']", "timeout": 20000},
            {"type": "wait", "condition": "networkidle"},
            {"type": "click", "selector": "text=我的工作台"},
            {"type": "delay", "duration": 1000},
            {"type": "click", "selector": "text=云脑任务"}
        ]
    },
    "custom": {
        "name": "自定义网站",
        "url": "",
        "login_method": "custom",
        "credentials_fields": [
            {"key": "username", "label": "用户名", "type": "text"},
            {"key": "password", "label": "密码", "type": "password"}
        ],
        "actions": []
    }
}

def get_template(template_id: str):
    """获取模板配置"""
    return SITE_TEMPLATES.get(template_id)

def get_all_templates():
    """获取所有模板"""
    return [
        {"id": key, "name": value["name"]}
        for key, value in SITE_TEMPLATES.items()
    ]
