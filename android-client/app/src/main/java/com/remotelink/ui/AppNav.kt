package com.remotelink.ui

import android.content.Intent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import com.remotelink.RL
import com.remotelink.session.LinkService
import com.remotelink.session.LinkState
import com.remotelink.ui.screens.AppsScreen
import com.remotelink.ui.screens.HomeScreen
import com.remotelink.ui.screens.KeyboardScreen
import com.remotelink.ui.screens.LoginScreen
import com.remotelink.ui.screens.RemoteScreenScreen
import com.remotelink.ui.screens.SettingsScreen
import com.remotelink.ui.screens.StatusScreen
import com.remotelink.ui.screens.SystemScreen
import com.remotelink.ui.screens.TouchpadScreen
import com.remotelink.ui.theme.Hud

/** Things only an Activity can do (permission dialogs, opening Settings screens). */
class HostActions(val requestProjection: () -> Unit, val requestNotifications: () -> Unit, val open: (Intent) -> Unit)

val LocalHost = staticCompositionLocalOf<HostActions> { error("HostActions not provided") }

@Composable
fun AppRoot() {
    val ctx = LocalContext.current
    val nav = rememberNavController()
    val link by RL.link.state.collectAsStateWithLifecycle()
    val route = nav.currentBackStackEntryAsState().value?.destination?.route
    val start = if (RL.link.hasCredentials()) "home" else "login"

    fun toLogin() { nav.navigate("login") { popUpTo(nav.graph.id) { inclusive = true } } }
    LaunchedEffect(Unit) { if (RL.link.hasCredentials()) LinkService.start(ctx) }
    LaunchedEffect(link, route) { // session revoked / password changed / different laptop: go back to sign-in
        val l = link
        if (l is LinkState.AuthFailed && route != null && route != "login") toLogin()
    }

    fun mode(r: String) = nav.navigate(r) { popUpTo("home"); launchSingleTop = true }
    val back = { nav.popBackStack(); Unit }

    NavHost(nav, startDestination = start, modifier = Modifier.fillMaxSize().background(Hud.Bg).navigationBarsPadding()) {
        composable("login") { LoginScreen { nav.navigate("home") { popUpTo("login") { inclusive = true } } } }
        composable("home") { HomeScreen { nav.navigate(it) { launchSingleTop = true } } }
        composable("screen") { RemoteScreenScreen(back, ::mode) }
        composable("touchpad") { TouchpadScreen(back, ::mode) }
        composable("keyboard") { KeyboardScreen(back, ::mode) }
        composable("system") { SystemScreen(back, ::mode) }
        composable("apps") { AppsScreen(back, ::mode) }
        composable("status") { StatusScreen(back) }
        composable("settings") { SettingsScreen(back) { toLogin() } }
    }
}
