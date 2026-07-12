export type PickedAction = {
  type?: string;
  value?: string;
  [key: string]: any;
};

export function applyPickedFillValue<T extends PickedAction>(action: T, fillValue: string): T {
  const concreteValue = fillValue.trim();
  if (action?.type !== 'fill' || !concreteValue) {
    return action;
  }

  return {
    ...action,
    value: concreteValue,
  };
}

export function hasFillAction(actions: unknown): boolean {
  return Array.isArray(actions) && actions.some((action) => action?.type === 'fill');
}
