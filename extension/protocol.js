// Private pipe namespaces. Keep allocations synchronized with bridge-protocol.h.
export const Command = Object.freeze({MOTION: 1, BUTTON: 2, AXIS: 3, FOCUS: 4,
    OUTPUT: 8, KEYBOARD_FOCUS: 9, KEY: 10, MODIFIERS: 11, POPUP_DISMISS: 12, PAINT: 13,
    TEXT: 14, TOUCH_DOWN: 15, TOUCH_MOTION: 16, TOUCH_UP: 17, TOUCH_CANCEL: 18});
export const Record = Object.freeze({IMAGE: 0, REMOVE: 1, STATE: 2, CURSOR_IMAGE: 3,
    CURSOR: 4, VIEWPORT: 5, KEYBOARD: 6, POPUP_GRAB: 7, PATCH: 8, PAINT: 9, TEXT: 10, TOUCH: 11});
