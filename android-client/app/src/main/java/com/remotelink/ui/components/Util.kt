package com.remotelink.ui.components

import android.content.ContentValues
import android.content.Context
import android.os.Environment
import android.provider.MediaStore
import android.widget.Toast
import com.remotelink.core.AppLog

fun Context.toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()

object Gallery {
    /** Saves a JPEG to Pictures/RemoteLink (no storage permission needed on Android 10+). */
    fun saveJpeg(ctx: Context, bytes: ByteArray, prefix: String = "laptop"): Boolean = try {
        val cv = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, "RemoteLink-$prefix-${System.currentTimeMillis()}.jpg")
            put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
            put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/RemoteLink")
        }
        val uri = ctx.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, cv)!!
        ctx.contentResolver.openOutputStream(uri)!!.use { it.write(bytes) }
        true
    } catch (e: Exception) {
        AppLog.w("saving screenshot failed", e)
        false
    }
}
