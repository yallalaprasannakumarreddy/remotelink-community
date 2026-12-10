package com.remotelink

import android.content.Context
import com.remotelink.phonecontrol.PhoneCommands
import com.remotelink.phonecontrol.PhoneScreenStreamer
import com.remotelink.remote.Actions
import com.remotelink.remote.InputSender
import com.remotelink.remote.VideoSession
import com.remotelink.security.SecureStore
import com.remotelink.session.LinkClient
import com.remotelink.session.OfflineQueue
import com.remotelink.settings.SettingsStore

/** Tiny service locator: one instance of each component per process (UI, services and receivers share them). */
object RL {
    lateinit var app: Context private set
    lateinit var settings: SettingsStore private set
    lateinit var secure: SecureStore private set
    lateinit var link: LinkClient private set
    lateinit var queue: OfflineQueue private set
    lateinit var video: VideoSession private set
    lateinit var input: InputSender private set
    lateinit var actions: Actions private set
    lateinit var phone: PhoneCommands private set
    lateinit var phoneScreen: PhoneScreenStreamer private set
    @Volatile private var ready = false

    @Synchronized
    fun ensureInit(context: Context) {
        if (ready) return
        app = context.applicationContext
        settings = SettingsStore(app)
        secure = SecureStore(app)
        queue = OfflineQueue(app)
        link = LinkClient(app, settings, secure)
        video = VideoSession(app, link, settings)
        input = InputSender(link)
        actions = Actions(link, queue)
        phoneScreen = PhoneScreenStreamer(app, link)
        phone = PhoneCommands(app, link, settings, phoneScreen)
        link.phoneHandler = phone
        link.fastPing = { video.active || phoneScreen.sending }
        link.onOnline = {
            actions.flushQueue()
            phone.onLinkOnline()
        }
        ready = true
    }
}
