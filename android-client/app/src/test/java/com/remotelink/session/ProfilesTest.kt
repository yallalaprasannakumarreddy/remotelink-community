package com.remotelink.session

import com.remotelink.settings.AppSettings
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ProfilesTest {
    @Test
    fun acceptsTunnelHostnamesAndUrls() {
        assertTrue(Profiles.isValidTunnelAddress(""))
        assertTrue(Profiles.isValidTunnelAddress("example-test.trycloudflare.com"))
        assertTrue(Profiles.isValidTunnelAddress("https://example-test.trycloudflare.com"))
        assertTrue(Profiles.isValidTunnelAddress("wss://tunnel.example.com:8443"))
    }

    @Test
    fun rejectsMalformedTunnelOverrides() {
        assertFalse(Profiles.isValidTunnelAddress("94:BB:43:BD:8B:30"))
        assertFalse(Profiles.isValidTunnelAddress("https://tunnel.example.com:99999"))
        assertFalse(Profiles.isValidTunnelAddress("file://tunnel.example.com"))
        assertFalse(Profiles.isValidTunnelAddress("https://user@tunnel.example.com"))
        assertFalse(Profiles.isValidTunnelAddress("https://tunnel.example.com/path"))
    }

    @Test
    fun ignoresMalformedSavedTunnelPath() {
        val settings = AppSettings(host = "laptop.example.com", tunnelUrl = "94:BB:43:BD:8B:30")
        val paths = Profiles.build(settings, onWifi = false, tunnelCache = null)
        assertTrue(paths.none { it.name == "TUNNEL" })
    }
}
