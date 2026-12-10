package com.remotelink

import android.app.Application
import com.remotelink.core.AppLog

class RemoteLinkApp : Application() {
    override fun onCreate() {
        super.onCreate()
        RL.ensureInit(this)
        AppLog.i("RemoteLink started")
    }
}
