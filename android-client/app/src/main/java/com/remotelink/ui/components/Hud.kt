package com.remotelink.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import com.remotelink.ui.theme.Hud

/** Rectangle with two cut corners - the HUD frame used by every panel and button. */
class ChamferShape(private val cut: Dp) : Shape {
    override fun createOutline(size: Size, layoutDirection: LayoutDirection, density: Density): Outline {
        val c = with(density) { cut.toPx() }.coerceAtMost(minOf(size.width, size.height) / 2f)
        return Outline.Generic(Path().apply {
            moveTo(c, 0f); lineTo(size.width, 0f); lineTo(size.width, size.height - c); lineTo(size.width - c, size.height)
            lineTo(0f, size.height); lineTo(0f, c); close()
        })
    }
}

val PanelShape = ChamferShape(10.dp)
val ButtonShape = ChamferShape(7.dp)

@Composable
fun HudPanel(modifier: Modifier = Modifier, title: String? = null, accent: Color = Hud.Line, content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier.fillMaxWidth().clip(PanelShape).background(Hud.Panel).border(BorderStroke(1.dp, accent), PanelShape).padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        if (title != null) Text(title.uppercase(), style = MaterialTheme.typography.labelMedium, color = Hud.Cyan)
        content()
    }
}

@Composable
fun HudButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, primary: Boolean = false, danger: Boolean = false, enabled: Boolean = true) {
    val tint = when { !enabled -> Hud.Dim.copy(alpha = 0.5f); danger -> Hud.Red; primary -> Hud.Cyan; else -> Hud.Ink }
    Box(
        modifier.clip(ButtonShape).border(BorderStroke(1.dp, if (primary || danger) tint else Hud.Line), ButtonShape)
            .background(if (primary || danger) tint.copy(alpha = 0.12f) else Hud.PanelHi)
            .clickable(enabled = enabled, onClick = onClick).padding(horizontal = 14.dp, vertical = 11.dp),
        contentAlignment = Alignment.Center,
    ) { Text(text.uppercase(), style = MaterialTheme.typography.labelLarge, color = tint) }
}

@Composable
fun StatusPill(text: String, color: Color, modifier: Modifier = Modifier) {
    Row(
        modifier.clip(ChamferShape(5.dp)).border(BorderStroke(1.dp, color), ChamferShape(5.dp)).background(color.copy(alpha = 0.10f))
            .padding(horizontal = 10.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(7.dp).clip(CircleShape).background(color))
        Spacer(Modifier.width(7.dp))
        Text(text.uppercase(), style = MaterialTheme.typography.labelMedium, color = color)
    }
}

@Composable
fun HudTopBar(title: String, onBack: (() -> Unit)? = null, right: @Composable RowScope.() -> Unit = {}) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        if (onBack != null) {
            Text("‹", style = MaterialTheme.typography.headlineMedium, color = Hud.Cyan, modifier = Modifier.clickable(onClick = onBack).padding(end = 14.dp, start = 4.dp))
        }
        Text(title.uppercase(), style = MaterialTheme.typography.titleLarge, color = Hud.Ink, modifier = Modifier.weight(1f))
        right()
    }
    Box(Modifier.fillMaxWidth().height(1.dp).background(Hud.Line))
}

@Composable
fun KeyValue(label: String, value: String, valueColor: Color = Hud.Ink) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(label, style = MaterialTheme.typography.bodyMedium, color = Hud.Dim)
        Text(value, style = MaterialTheme.typography.bodyMedium, color = valueColor)
    }
}

@Composable
fun HudSlider(label: String, value: Float, onChangeFinished: (Float) -> Unit, range: ClosedFloatingPointRange<Float> = 0f..100f, display: (Float) -> String = { it.toInt().toString() }) {
    var v by androidx.compose.runtime.remember(value) { androidx.compose.runtime.mutableFloatStateOf(value) }
    Column {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(label, style = MaterialTheme.typography.bodyMedium, color = Hud.Dim)
            Text(display(v), style = MaterialTheme.typography.bodyMedium, color = Hud.Cyan)
        }
        Slider(
            value = v, onValueChange = { v = it }, onValueChangeFinished = { onChangeFinished(v) }, valueRange = range,
            colors = SliderDefaults.colors(thumbColor = Hud.Cyan, activeTrackColor = Hud.Cyan, inactiveTrackColor = Hud.Line),
        )
    }
}

@Composable
fun SwitchRow(title: String, subtitle: String? = null, checked: Boolean, enabled: Boolean = true, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge, color = if (enabled) Hud.Ink else Hud.Dim)
            if (subtitle != null) Text(subtitle, style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
        }
        Switch(
            checked = checked, onCheckedChange = onChange, enabled = enabled,
            colors = SwitchDefaults.colors(checkedThumbColor = Hud.Bg, checkedTrackColor = Hud.Cyan, uncheckedThumbColor = Hud.Dim, uncheckedTrackColor = Hud.PanelHi, uncheckedBorderColor = Hud.Line),
        )
    }
}

@Composable
fun ChipRow(options: List<Pair<String, String>>, selected: String, onSelect: (String) -> Unit) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        options.forEach { (value, label) ->
            val on = value == selected
            Box(
                Modifier.weight(1f).clip(ButtonShape).border(BorderStroke(1.dp, if (on) Hud.Cyan else Hud.Line), ButtonShape)
                    .background(if (on) Hud.Cyan.copy(alpha = 0.14f) else Hud.PanelHi).clickable { onSelect(value) }.padding(vertical = 9.dp),
                contentAlignment = Alignment.Center,
            ) { Text(label.uppercase(), style = MaterialTheme.typography.labelMedium, color = if (on) Hud.Cyan else Hud.Dim) }
        }
    }
}

@Composable
fun hudFieldColors() = androidx.compose.material3.OutlinedTextFieldDefaults.colors(
    focusedBorderColor = Hud.Cyan, unfocusedBorderColor = Hud.Line, focusedTextColor = Hud.Ink, unfocusedTextColor = Hud.Ink,
    cursorColor = Hud.Cyan, focusedLabelColor = Hud.Cyan, unfocusedLabelColor = Hud.Dim,
    focusedContainerColor = Hud.Panel, unfocusedContainerColor = Hud.Panel,
)

/** Bottom strip to jump between the five remote-use modes. */
@Composable
fun ModeBar(current: String, onSelect: (String) -> Unit) {
    val modes = listOf("screen" to "Screen", "touchpad" to "Pad", "keyboard" to "Keys", "system" to "System", "apps" to "Apps")
    Box(Modifier.fillMaxWidth().height(1.dp).background(Hud.Line))
    Row(Modifier.fillMaxWidth().background(Hud.Panel).padding(horizontal = 8.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        modes.forEach { (route, label) ->
            val on = route == current
            Box(
                Modifier.weight(1f).clip(ButtonShape).border(BorderStroke(1.dp, if (on) Hud.Cyan else Color.Transparent), ButtonShape)
                    .background(if (on) Hud.Cyan.copy(alpha = 0.12f) else Color.Transparent).clickable { onSelect(route) }.padding(vertical = 10.dp),
                contentAlignment = Alignment.Center,
            ) { Text(label.uppercase(), style = MaterialTheme.typography.labelMedium, color = if (on) Hud.Cyan else Hud.Dim) }
        }
    }
}
