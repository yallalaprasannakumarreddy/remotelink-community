package com.remotelink.remote

import android.view.KeyEvent

/** Windows virtual-key codes used by the on-screen keys and the Android -> Windows key map. */
object Vk {
    const val BACK = 0x08; const val TAB = 0x09; const val ENTER = 0x0D; const val SHIFT = 0x10; const val CTRL = 0x11; const val ALT = 0x12
    const val ESC = 0x1B; const val SPACE = 0x20; const val PGUP = 0x21; const val PGDN = 0x22; const val END = 0x23; const val HOME = 0x24
    const val LEFT = 0x25; const val UP = 0x26; const val RIGHT = 0x27; const val DOWN = 0x28; const val PRTSC = 0x2C; const val INSERT = 0x2D
    const val DELETE = 0x2E; const val WIN = 0x5B; const val F1 = 0x70
    const val A = 0x41; const val C = 0x43; const val D = 0x44; const val V = 0x56; const val X = 0x58; const val Z = 0x5A; const val L = 0x4C
    fun f(n: Int) = F1 + n - 1
}

fun androidKeyToVk(code: Int): Int? = when (code) {
    KeyEvent.KEYCODE_DEL -> Vk.BACK
    KeyEvent.KEYCODE_FORWARD_DEL -> Vk.DELETE
    KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> Vk.ENTER
    KeyEvent.KEYCODE_TAB -> Vk.TAB
    KeyEvent.KEYCODE_ESCAPE -> Vk.ESC
    KeyEvent.KEYCODE_DPAD_LEFT -> Vk.LEFT
    KeyEvent.KEYCODE_DPAD_UP -> Vk.UP
    KeyEvent.KEYCODE_DPAD_RIGHT -> Vk.RIGHT
    KeyEvent.KEYCODE_DPAD_DOWN -> Vk.DOWN
    KeyEvent.KEYCODE_MOVE_HOME -> Vk.HOME
    KeyEvent.KEYCODE_MOVE_END -> Vk.END
    KeyEvent.KEYCODE_PAGE_UP -> Vk.PGUP
    KeyEvent.KEYCODE_PAGE_DOWN -> Vk.PGDN
    KeyEvent.KEYCODE_INSERT -> Vk.INSERT
    in KeyEvent.KEYCODE_F1..KeyEvent.KEYCODE_F12 -> Vk.f(code - KeyEvent.KEYCODE_F1 + 1)
    else -> null
}
