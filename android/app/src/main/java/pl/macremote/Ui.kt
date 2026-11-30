package pl.macremote

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView

/** Kolory i małe pomocnicze funkcje do budowania widoków w kodzie (bez XML). */
object C {
    const val BG = 0xFF0F1115.toInt()
    const val CARD = 0xFF1A1D25.toInt()
    const val CARD2 = 0xFF20242E.toInt()
    const val LINE = 0xFF2A2F3A.toInt()
    const val TEXT = 0xFFE8EAF0.toInt()
    const val MUTED = 0xFF8B91A1.toInt()
    const val ACCENT = 0xFF3B82F6.toInt()
    const val OK = 0xFF22C55E.toInt()
    const val ERR = 0xFFEF4444.toInt()
    const val WARN = 0xFFF59E0B.toInt()
}

fun Context.dp(v: Number): Int =
    TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()

fun Context.rounded(fill: Int, radiusDp: Number, stroke: Int? = null): GradientDrawable =
    GradientDrawable().apply {
        setColor(fill)
        cornerRadius = dp(radiusDp).toFloat()
        if (stroke != null) setStroke(dp(1), stroke)
    }

fun Context.ripple(radiusDp: Number): Drawable =
    RippleDrawable(ColorStateList.valueOf(0x33FFFFFF), null, rounded(Color.WHITE, radiusDp))

fun Context.text(
    s: CharSequence = "",
    sizeSp: Float = 16f,
    color: Int = C.TEXT,
    bold: Boolean = false,
): TextView = TextView(this).apply {
    text = s
    textSize = sizeSp
    setTextColor(color)
    if (bold) typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
}

fun Context.primaryButton(label: String, onClick: () -> Unit): Button = Button(this).apply {
    text = label
    isAllCaps = false
    textSize = 16f
    setTextColor(Color.WHITE)
    background = rounded(C.ACCENT, 12)
    foreground = ripple(12)
    stateListAnimator = null
    setPadding(dp(20), dp(12), dp(20), dp(12))
    setOnClickListener { onClick() }
}

fun Context.iconButton(label: String, onClick: () -> Unit): TextView = text(label, 20f).apply {
    gravity = Gravity.CENTER
    background = rounded(C.CARD2, 12, C.LINE)
    foreground = ripple(12)
    minWidth = dp(48)
    minHeight = dp(48)
    setPadding(dp(12), dp(6), dp(12), dp(6))
    isClickable = true
    setOnClickListener { onClick() }
}

fun Context.input(hint: String, password: Boolean = false): EditText = EditText(this).apply {
    this.hint = hint
    setHintTextColor(C.MUTED)
    setTextColor(C.TEXT)
    textSize = 16f
    isSingleLine = true
    background = rounded(C.CARD, 12, C.LINE)
    setPadding(dp(14), dp(12), dp(14), dp(12))
    inputType = if (password) InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
    else InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
}

fun Context.statusDot(color: Int): View = View(this).apply {
    background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(color) }
}

fun Context.divider(): View = View(this).apply { background = ColorDrawable(C.LINE) }

fun lp(w: Int, h: Int, weight: Float = 0f) = LinearLayout.LayoutParams(w, h, weight)

const val MATCH = LinearLayout.LayoutParams.MATCH_PARENT
const val WRAP = LinearLayout.LayoutParams.WRAP_CONTENT

fun parseColorOr(s: String?, fallback: Int): Int =
    if (s.isNullOrBlank()) fallback else runCatching { Color.parseColor(s.trim()) }.getOrDefault(fallback)
