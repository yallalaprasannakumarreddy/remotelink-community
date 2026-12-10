package com.remotelink.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import com.remotelink.R

/** Deep-navy HUD palette: cyan = live/active, amber = attention/offline, red = danger, green = connected session. */
object Hud {
    val Bg = Color(0xFF050C15)
    val Panel = Color(0xFF0A1624)
    val PanelHi = Color(0xFF0E2033)
    val Line = Color(0xFF15304A)
    val Ink = Color(0xFFD6ECF7)
    val Dim = Color(0xFF6F8DA3)
    val Cyan = Color(0xFF3FE0FF)
    val Amber = Color(0xFFFFB347)
    val Red = Color(0xFFFF5D6C)
    val Green = Color(0xFF52E0A1)
}

val DisplayFont = FontFamily(Font(R.font.chakra_petch_medium, FontWeight.Medium), Font(R.font.chakra_petch_semibold, FontWeight.SemiBold))
val BodyFont = FontFamily(Font(R.font.barlow_semicondensed_regular, FontWeight.Normal), Font(R.font.barlow_semicondensed_medium, FontWeight.Medium))

private val type = Typography(
    headlineMedium = TextStyle(fontFamily = DisplayFont, fontWeight = FontWeight.SemiBold, fontSize = 26.sp, letterSpacing = 2.sp),
    titleLarge = TextStyle(fontFamily = DisplayFont, fontWeight = FontWeight.SemiBold, fontSize = 19.sp, letterSpacing = 1.6.sp),
    titleMedium = TextStyle(fontFamily = DisplayFont, fontWeight = FontWeight.Medium, fontSize = 15.sp, letterSpacing = 1.2.sp),
    bodyLarge = TextStyle(fontFamily = BodyFont, fontWeight = FontWeight.Normal, fontSize = 17.sp),
    bodyMedium = TextStyle(fontFamily = BodyFont, fontWeight = FontWeight.Normal, fontSize = 15.sp),
    bodySmall = TextStyle(fontFamily = BodyFont, fontWeight = FontWeight.Normal, fontSize = 13.sp),
    labelLarge = TextStyle(fontFamily = DisplayFont, fontWeight = FontWeight.Medium, fontSize = 12.sp, letterSpacing = 1.6.sp),
    labelMedium = TextStyle(fontFamily = DisplayFont, fontWeight = FontWeight.Medium, fontSize = 11.sp, letterSpacing = 1.6.sp),
    labelSmall = TextStyle(fontFamily = BodyFont, fontWeight = FontWeight.Medium, fontSize = 11.sp, letterSpacing = 1.2.sp),
)

@Composable
fun RemoteLinkTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Hud.Cyan, onPrimary = Hud.Bg, secondary = Hud.Amber, background = Hud.Bg, onBackground = Hud.Ink,
            surface = Hud.Panel, onSurface = Hud.Ink, surfaceVariant = Hud.PanelHi, onSurfaceVariant = Hud.Dim,
            outline = Hud.Line, error = Hud.Red,
        ),
        typography = type, content = content,
    )
}
