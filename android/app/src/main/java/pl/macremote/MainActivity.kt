package pl.macremote

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.SharedPreferences
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.widget.FrameLayout
import android.widget.GridLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.util.concurrent.Executors

/** Sparowany komputer (Mac lub Windows) i jego aktualny stan na tablecie. */
class Computer(var name: String, var os: String, var api: MacApi) {
    val key: String get() = "${api.host}:${api.port}"
    var profiles: List<Profile> = emptyList()
    var statusColor: Int = C.MUTED
    var statusMsg: String = "Łączenie…"
    var statusSticky = false
    var unauthorized = false
    var logTitle: String = ""
    var logLines: List<LogLine> = emptyList()
    var media: MediaState? = null
    var mediaSupported = true
    var draggingVolume = false
    var stats: Stats? = null
    var statsSupported = true
}

data class LogLine(val text: String, val color: Int = C.TEXT, val size: Float = 15f, val indent: Boolean = false)

class MainActivity : Activity() {

    private lateinit var prefs: SharedPreferences
    private lateinit var root: FrameLayout
    private val io = Executors.newCachedThreadPool()
    private val main = Handler(Looper.getMainLooper())

    private val computers = ArrayList<Computer>()

    private data class Connected(val info: ServerInfo, val api: MacApi, val profiles: List<Profile>)

    // Ekran dodawania komputera
    private var discovery: MacDiscovery? = null
    private var foundList: LinearLayout? = null
    private var connectStatus: TextView? = null
    private var connecting = false
    private var lastFound: List<FoundMac> = emptyList()

    // Ekran profili
    private class Pane(val grid: GridLayout, val log: LinearLayout, val dot: View, val status: TextView,
                       val stats: TextView, val media: MediaViews)

    private class MediaViews(val track: TextView, val controls: View, val play: TextView, val mute: TextView,
                             val seek: SeekBar, val volText: TextView)
    private val panes = HashMap<String, Pane>()
    private var panesBox: LinearLayout? = null
    private val running = HashSet<String>() // "komputer|profil"
    private var onDashboard = false

    private var tick = 0
    private val healthCheck = object : Runnable {
        override fun run() {
            if (tick++ % 2 == 0) refreshAll(quiet = true)
            for (c in computers.toList()) {
                refreshMedia(c)
                refreshStats(c)
            }
            main.postDelayed(this, 5_000)
        }
    }

    // ------------------------------------------------------------------ cykl życia

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = getSharedPreferences("macremote", Context.MODE_PRIVATE)

        root = FrameLayout(this).apply { setBackgroundColor(C.BG) }
        setupWindow()
        setContentView(root)

        loadComputers()
        if (computers.isNotEmpty()) showDashboard() else showConnect()
    }

    override fun onResume() {
        super.onResume()
        if (onDashboard) {
            main.removeCallbacks(healthCheck)
            main.post(healthCheck)
        } else {
            discovery?.start()
        }
    }

    override fun onPause() {
        super.onPause()
        main.removeCallbacks(healthCheck)
        discovery?.stop()
    }

    override fun onDestroy() {
        super.onDestroy()
        io.shutdownNow()
    }

    @Suppress("DEPRECATION", "OVERRIDE_DEPRECATION")
    override fun onBackPressed() {
        if (!onDashboard && computers.isNotEmpty()) showDashboard() else super.onBackPressed()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        if (onDashboard) renderAll()
    }

    @Suppress("DEPRECATION")
    private fun setupWindow() {
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false)
        }
        window.statusBarColor = C.BG
        window.navigationBarColor = C.BG
        root.setOnApplyWindowInsetsListener { v, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val i = insets.getInsets(
                    WindowInsets.Type.systemBars() or WindowInsets.Type.ime() or WindowInsets.Type.displayCutout()
                )
                v.setPadding(i.left, i.top, i.right, i.bottom)
            } else {
                v.setPadding(
                    insets.systemWindowInsetLeft, insets.systemWindowInsetTop,
                    insets.systemWindowInsetRight, insets.systemWindowInsetBottom
                )
            }
            insets
        }
    }

    // ------------------------------------------------------------------ zapis listy komputerów

    private fun loadComputers() {
        computers.clear()
        val raw = prefs.getString("computers", null)
        if (raw != null) {
            runCatching {
                val arr = JSONArray(raw)
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    val api = MacApi(o.getString("host"), o.optInt("port", 8765), o.getString("token"))
                    computers += Computer(o.optString("name", api.host), o.optString("os", ""), api)
                }
            }
            return
        }
        // Przejście ze starszej wersji (jeden komputer)
        val host = prefs.getString("host", null) ?: return
        val port = prefs.getInt("port", 8765)
        val token = prefs.getString("token@$host:$port", null) ?: return
        computers += Computer(prefs.getString("name", host) ?: host, prefs.getString("os", "") ?: "",
            MacApi(host, port, token))
        saveComputers()
    }

    private fun saveComputers() {
        val arr = JSONArray()
        for (c in computers) {
            arr.put(JSONObject()
                .put("host", c.api.host).put("port", c.api.port)
                .put("name", c.name).put("os", c.os).put("token", c.api.token))
        }
        prefs.edit().putString("computers", arr.toString()).apply()
    }

    // ------------------------------------------------------------------ pomocnicze

    private fun <T> bg(work: () -> T, done: (Result<T>) -> Unit) {
        io.execute {
            val r = runCatching(work)
            runOnUiThread { if (!isFinishing && !isDestroyed) done(r) }
        }
    }

    private fun osIcon(os: String) = when (os) {
        "windows" -> "🪟"
        "mac" -> "🍏"
        else -> "💻"
    }

    private fun label(c: Computer) = "${osIcon(c.os)} ${c.name}"

    private fun deviceName(): String =
        Settings.Global.getString(contentResolver, Settings.Global.DEVICE_NAME)?.takeIf { it.isNotBlank() }
            ?: "${Build.MANUFACTURER} ${Build.MODEL}"

    private fun friendlyError(e: Throwable): String = when (e) {
        is ApiException -> e.message ?: "Błąd serwera"
        is ConnectException, is NoRouteToHostException, is UnknownHostException ->
            "Nie mogę połączyć się z komputerem. Czy serwer działa i oba urządzenia są w tej samej sieci Wi-Fi?"
        is SocketTimeoutException -> "Komputer nie odpowiada (przekroczony czas)."
        else -> e.message ?: e.javaClass.simpleName
    }

    /** Kolumna o ograniczonej szerokości, wyśrodkowana - ładnie wygląda na tablecie. */
    private fun centeredColumn(maxWidthDp: Int): Pair<ScrollView, LinearLayout> {
        val scroll = ScrollView(this).apply { isFillViewport = true }
        val frame = FrameLayout(this)
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(20), dp(20), dp(28))
        }
        val widthPx = minOf(resources.displayMetrics.widthPixels, dp(maxWidthDp))
        frame.addView(col, FrameLayout.LayoutParams(widthPx, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER_HORIZONTAL))
        scroll.addView(frame, ViewGroup.LayoutParams(MATCH, WRAP))
        return scroll to col
    }

    // ================================================================== EKRAN: DODAJ KOMPUTER

    private fun showConnect(message: String? = null) {
        onDashboard = false
        main.removeCallbacks(healthCheck)
        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        root.removeAllViews()

        val (scroll, col) = centeredColumn(560)

        if (computers.isNotEmpty()) {
            col.addView(text("‹  Wróć do profili", 16f, C.ACCENT, bold = true).apply {
                setPadding(0, dp(4), 0, dp(16))
                isClickable = true
                setOnClickListener { showDashboard() }
            })
        }
        col.addView(text(if (computers.isEmpty()) "Desk Remote" else "Dodaj komputer", 30f, bold = true))
        col.addView(text(
            "Steruj Makiem i komputerem z Windows - nawet kilkoma naraz. " +
                "Urządzenia muszą być w tej samej sieci Wi-Fi.", 15f, C.MUTED
        ).apply { setPadding(0, dp(4), 0, dp(24)) })

        // --- wykryte komputery
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        header.addView(text("Znalezione w sieci", 13f, C.MUTED, bold = true).apply { isAllCaps = true }, lp(0, WRAP, 1f))
        header.addView(ProgressBar(this).apply {
            isIndeterminate = true
            indeterminateTintList = ColorStateList.valueOf(C.MUTED)
        }, lp(dp(18), dp(18)))
        col.addView(header)

        foundList = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, dp(10), 0, 0)
        }
        col.addView(foundList)
        renderFound(emptyList())

        // --- ręcznie
        col.addView(text("Albo wpisz ręcznie", 13f, C.MUTED, bold = true).apply {
            isAllCaps = true
            setPadding(0, dp(28), 0, dp(10))
        })
        val addr = input("Adres komputera, np. 192.168.1.23 lub 192.168.1.23:8765").apply {
            setText(prefs.getString("manualAddr", ""))
        }
        col.addView(addr, lp(MATCH, WRAP))
        val tok = input("Token (opcjonalnie - bez niego komputer zapyta o zgodę)", password = true).apply {
            imeOptions = EditorInfo.IME_ACTION_GO
        }
        col.addView(tok, lp(MATCH, WRAP).apply { topMargin = dp(10) })

        val go = {
            val parsed = parseAddress(addr.text.toString())
            if (parsed == null) {
                setConnectStatus("Wpisz poprawny adres komputera.", C.ERR)
            } else {
                prefs.edit().putString("manualAddr", addr.text.toString().trim()).apply()
                val t = tok.text.toString().trim().ifEmpty { parsed.third }
                connectTo(parsed.first, parsed.second, null, t, ::setConnectStatus)
            }
        }
        tok.setOnEditorActionListener { _, _, _ -> go(); true }
        col.addView(primaryButton("Połącz") { go() }, lp(MATCH, WRAP).apply { topMargin = dp(14) })

        connectStatus = text(message ?: "", 15f, if (message != null) C.ERR else C.MUTED).apply {
            setPadding(0, dp(16), 0, 0)
            visibility = if (message != null) View.VISIBLE else View.GONE
        }
        col.addView(connectStatus)

        col.addView(text(
            "Na komputerze uruchom serwer:  python3 server.py (Mac)  lub  start-windows.bat (Windows)\n" +
                "W emulatorze Android Studio wpisz adres 10.0.2.2 (to komputer, na którym działa emulator).",
            13f, C.MUTED
        ).apply { setPadding(0, dp(28), 0, 0) })

        root.addView(scroll, FrameLayout.LayoutParams(MATCH, MATCH))

        discovery?.stop()
        discovery = MacDiscovery(this) { renderFound(it) }.also { it.start() }
    }

    private fun renderFound(macs: List<FoundMac>) {
        lastFound = macs
        val list = foundList ?: return
        list.removeAllViews()
        if (macs.isEmpty()) {
            list.addView(text("Szukam komputerów z uruchomionym serwerem…", 15f, C.MUTED).apply {
                background = rounded(C.CARD, 14, C.LINE)
                setPadding(dp(16), dp(18), dp(16), dp(18))
            }, lp(MATCH, WRAP))
            return
        }
        for (m in macs) {
            val paired = computers.any { it.key == "${m.host}:${m.port}" }
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = rounded(C.CARD2, 14, C.LINE)
                foreground = ripple(14)
                setPadding(dp(16), dp(14), dp(16), dp(14))
                isClickable = true
                setOnClickListener {
                    if (paired) showDashboard() else connectTo(m.host, m.port, m.name, null, ::setConnectStatus)
                }
            }
            row.addView(text(osIcon(m.os), 28f), lp(WRAP, WRAP))
            val texts = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(14), 0, 0, 0)
            }
            texts.addView(text(m.name, 18f, bold = true))
            texts.addView(text("${m.host}:${m.port}", 13f, C.MUTED))
            row.addView(texts, lp(0, WRAP, 1f))
            row.addView(if (paired) text("Połączony ✓", 15f, C.OK, bold = true)
                        else text("Połącz ›", 15f, C.ACCENT, bold = true))
            list.addView(row, lp(MATCH, WRAP).apply { bottomMargin = dp(10) })
        }
    }

    private fun setConnectStatus(msg: String, color: Int) {
        connectStatus?.apply {
            text = msg
            setTextColor(color)
            visibility = View.VISIBLE
        }
    }

    /** Akceptuje: "192.168.1.5", "192.168.1.5:8765", "http://192.168.1.5:8765/?token=abc". */
    private fun parseAddress(raw: String): Triple<String, Int, String?>? {
        val s = raw.trim()
        if (s.isEmpty()) return null
        val uri = Uri.parse(if (s.contains("://")) s else "http://$s")
        val host = uri.host?.takeIf { it.isNotBlank() } ?: return null
        val port = if (uri.port > 0) uri.port else 8765
        return Triple(host, port, uri.getQueryParameter("token"))
    }

    /**
     * Łączy się z komputerem (w razie potrzeby paruje) i dodaje go do listy.
     * [status] - gdzie pokazywać komunikaty (ekran dodawania albo status komputera na liście).
     */
    private fun connectTo(
        host: String, port: Int, knownName: String?, manualToken: String?,
        status: (String, Int) -> Unit,
    ) {
        if (connecting) return
        connecting = true
        status("Łączenie z ${knownName ?: host}…", C.MUTED)
        val saved = computers.firstOrNull { it.key == "$host:$port" }?.api?.token

        bg(work@{
            val info = MacApi(host, port, "").info()
            // 1) token wpisany ręcznie lub zapamiętany
            for (t in listOfNotNull(manualToken, saved)) {
                val a = MacApi(host, port, t)
                try {
                    return@work Connected(info, a, a.profiles())
                } catch (e: ApiException) {
                    if (e.code != 401) throw e
                }
            }
            // 2) parowanie - komputer pokaże okienko z pytaniem o zgodę
            runOnUiThread {
                status(
                    if (info.os == "windows") "Kliknij „Tak” w okienku na komputerze „${info.name}”…"
                    else "Kliknij „Pozwól” w okienku na Macu „${info.name}”…", C.WARN
                )
            }
            val a = MacApi(host, port, MacApi(host, port, "").pair(deviceName()))
            Connected(info, a, a.profiles())
        }) { r ->
            connecting = false
            r.onSuccess { (info, a, list) ->
                val existing = computers.firstOrNull { it.key == "${a.host}:${a.port}" }
                val c = existing ?: Computer(info.name, info.os, a).also { computers += it }
                c.name = info.name
                c.os = info.os
                c.api = a
                c.profiles = list
                c.unauthorized = false
                setComputerStatus(c, C.OK, "Połączono")
                saveComputers()
                discovery?.stop()
                discovery = null
                showDashboard()
            }.onFailure { status(friendlyError(it), C.ERR) }
        }
    }

    // ================================================================== EKRAN: PROFILE
    // Ekran podzielony: każdy komputer ma swoją połowę (w poziomie obok siebie, w pionie jeden pod drugim).

    private fun showDashboard() {
        onDashboard = true
        discovery?.stop()
        discovery = null
        root.removeAllViews()
        applyKeepScreenOn()

        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(8), dp(12), dp(12))
        }
        // --- cienki górny pasek
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(6), 0, 0, dp(10))
        }
        bar.addView(text("Desk Remote", 20f, bold = true), lp(0, WRAP, 1f))
        bar.addView(iconButton("＋") { showConnect() }, lp(WRAP, WRAP).apply { rightMargin = dp(8) })
        bar.addView(iconButton("⟳") { refreshAll(quiet = false) }, lp(WRAP, WRAP).apply { rightMargin = dp(8) })
        bar.addView(iconButton("⚙") { showSettings() }, lp(WRAP, WRAP))
        col.addView(bar)

        panesBox = LinearLayout(this)
        col.addView(panesBox, lp(MATCH, 0, 1f))
        root.addView(col, FrameLayout.LayoutParams(MATCH, MATCH))

        renderAll()
        main.removeCallbacks(healthCheck)
        main.post(healthCheck)
    }

    private fun isLandscape(): Boolean {
        val cfg = resources.configuration
        return cfg.screenWidthDp > cfg.screenHeightDp
    }

    /** Ile kolumn kafelków mieści się w jednej połowie ekranu. */
    private fun paneColumns(): Int {
        val cfg = resources.configuration
        val n = computers.size.coerceAtLeast(1)
        val w = if (isLandscape()) cfg.screenWidthDp / n else cfg.screenWidthDp
        return ((w - 40) / 200).coerceIn(1, 4)
    }

    private fun renderAll() {
        val box = panesBox ?: return
        box.removeAllViews()
        panes.clear()
        val land = isLandscape()
        box.orientation = if (land) LinearLayout.HORIZONTAL else LinearLayout.VERTICAL
        computers.forEachIndexed { i, c ->
            val params = if (land) lp(0, MATCH, 1f) else lp(MATCH, 0, 1f)
            if (i > 0) {
                if (land) params.leftMargin = dp(12) else params.topMargin = dp(12)
            }
            box.addView(buildPane(c), params)
        }
    }

    private fun buildPane(c: Computer): View {
        val pane = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(C.CARD, 20, C.LINE)
            clipToOutline = true
        }

        // --- nagłówek połowy: system, nazwa, status, menu
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(12), dp(10), dp(12))
        }
        val texts = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        texts.addView(text("${osIcon(c.os)}  ${c.name}", 19f, bold = true).apply { isSingleLine = true })
        val sub = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(3), 0, 0)
        }
        val dot = statusDot(c.statusColor)
        sub.addView(dot, lp(dp(9), dp(9)).apply { rightMargin = dp(7) })
        val status = text(c.statusMsg, 13f, if (c.statusColor == C.ERR) C.ERR else C.MUTED).apply { maxLines = 2 }
        sub.addView(status)
        texts.addView(sub)
        val statsLine = text("", 12f, C.MUTED).apply {
            setPadding(0, dp(3), 0, 0)
            visibility = View.GONE
        }
        texts.addView(statsLine)
        header.addView(texts, lp(0, WRAP, 1f))
        header.addView(iconButton("⋯") { showComputerMenu(c) }, lp(WRAP, WRAP))
        pane.addView(header)
        pane.addView(divider(), lp(MATCH, 1))

        // --- przewijana zawartość: kafelki + log
        val scroll = ScrollView(this).apply { isFillViewport = true }
        val inner = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(8), dp(8), dp(8), dp(12))
        }
        val grid = GridLayout(this).apply { useDefaultMargins = false }
        inner.addView(grid, lp(MATCH, WRAP))
        val log = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(C.BG, 14, C.LINE)
            setPadding(dp(14), dp(12), dp(14), dp(12))
            visibility = View.GONE
        }
        inner.addView(log, lp(MATCH, WRAP).apply { setMargins(dp(6), dp(10), dp(6), 0) })
        scroll.addView(inner, ViewGroup.LayoutParams(MATCH, WRAP))
        pane.addView(scroll, lp(MATCH, 0, 1f))

        // --- szybkie akcje
        pane.addView(divider(), lp(MATCH, 1))
        pane.addView(quickActionsRow(c), lp(MATCH, WRAP))

        // --- pasek muzyki i głośności (zawsze widoczny na dole połowy)
        pane.addView(divider(), lp(MATCH, 1))
        val (bar, mediaViews) = mediaBar(c)
        pane.addView(bar, lp(MATCH, WRAP))

        panes[c.key] = Pane(grid, log, dot, status, statsLine, mediaViews)
        fillGrid(c)
        renderLog(c)
        renderMedia(c)
        renderStats(c)
        return pane
    }

    private fun fillGrid(c: Computer) {
        val pane = panes[c.key] ?: return
        val g = pane.grid
        g.removeAllViews()
        g.columnCount = paneColumns()
        for (p in c.profiles) g.addView(profileCard(c, p), cellParams())
        g.addView(captureCard(c), cellParams())
    }

    private fun renderLog(c: Computer) {
        val box = panes[c.key]?.log ?: return
        box.removeAllViews()
        if (c.logLines.isEmpty()) {
            box.visibility = View.GONE
            return
        }
        box.addView(text(c.logTitle, 13f, C.MUTED).apply { setPadding(0, 0, 0, dp(6)) })
        for (l in c.logLines) {
            box.addView(text(l.text, l.size, l.color).apply {
                setPadding(if (l.indent) dp(28) else 0, dp(2), 0, dp(2))
            })
        }
        box.visibility = View.VISIBLE
    }

    private fun setComputerStatus(c: Computer, color: Int, msg: String, sticky: Boolean = false) {
        c.statusColor = color
        c.statusMsg = msg
        c.statusSticky = sticky
        panes[c.key]?.let { pane ->
            (pane.dot.background as? GradientDrawable)?.setColor(color)
            pane.status.text = msg
            pane.status.setTextColor(if (color == C.ERR) C.ERR else C.MUTED)
        }
    }

    private fun refreshAll(quiet: Boolean) {
        for (c in computers.toList()) refresh(c, quiet)
    }

    private fun isBusy(c: Computer) = running.any { it.startsWith(c.key + "|") }

    private fun refresh(c: Computer, quiet: Boolean) {
        if (isBusy(c)) return
        bg({ c.api.profiles() }) { r ->
            if (!onDashboard || c !in computers) return@bg
            r.onSuccess { list ->
                c.unauthorized = false
                if (!c.statusSticky || c.statusColor == C.ERR) setComputerStatus(c, C.OK, "Połączono")
                if (list != c.profiles) {
                    c.profiles = list
                    fillGrid(c)
                }
            }.onFailure { e ->
                if (e is ApiException && e.code == 401) {
                    c.unauthorized = true
                    setComputerStatus(c, C.ERR, "Komputer nie akceptuje już tego tabletu - ⋯ → Połącz ponownie", sticky = true)
                } else {
                    setComputerStatus(c, C.ERR, if (quiet) "Brak połączenia" else friendlyError(e))
                }
            }
        }
    }

    private fun cellParams() = GridLayout.LayoutParams(
        GridLayout.spec(GridLayout.UNDEFINED, GridLayout.FILL),
        GridLayout.spec(GridLayout.UNDEFINED, GridLayout.FILL, 1f),
    ).apply {
        width = 0
        height = GridLayout.LayoutParams.WRAP_CONTENT
        setMargins(dp(5), dp(5), dp(5), dp(5))
    }

    private fun runKey(c: Computer, p: Profile) = "${c.key}|${p.id}"

    private fun profileCard(c: Computer, p: Profile): View {
        val accent = parseColorOr(p.color, C.ACCENT)
        val isRunning = runKey(c, p) in running
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(C.CARD2, 16, if (isRunning) accent else C.LINE)
            foreground = ripple(16)
            clipToOutline = true
            minimumHeight = dp(140)
            isClickable = true
            setOnClickListener { runProfile(c, p) }
            setOnLongClickListener {
                performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
                showProfileMenu(c, p)
                true
            }
        }
        card.addView(View(this).apply { setBackgroundColor(accent) }, lp(MATCH, dp(4)))
        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(14))
        }
        body.addView(text(p.icon.ifBlank { "🖥️" }, 30f))
        body.addView(text(p.name, 19f, bold = true).apply { setPadding(0, dp(8), 0, dp(2)) })
        if (p.description.isNotBlank()) body.addView(text(p.description, 13f, C.MUTED))
        if (p.apps.isNotEmpty()) body.addView(text(p.apps.joinToString("  ·  "), 12f, C.MUTED).apply {
            setPadding(0, dp(8), 0, 0)
        })
        card.addView(body, lp(MATCH, 0, 1f))
        card.addView(ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            isIndeterminate = true
            indeterminateTintList = ColorStateList.valueOf(accent)
            visibility = if (isRunning) View.VISIBLE else View.INVISIBLE
        }, lp(MATCH, dp(6)))
        return card
    }

    /** Kafelek „+ Zapisz obecny układ” - zawsze na końcu siatki danego komputera. */
    private fun captureCard(c: Computer): View {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            background = GradientDrawable().apply {
                cornerRadius = dp(16).toFloat()
                setColor(0x00000000)
                setStroke(dp(2), C.LINE, dp(8).toFloat(), dp(6).toFloat())
            }
            foreground = ripple(16)
            minimumHeight = dp(140)
            setPadding(dp(16), dp(14), dp(16), dp(14))
            isClickable = true
            setOnClickListener { showCaptureDialog(c) }
        }
        card.addView(text("＋", 30f, C.ACCENT).apply { gravity = Gravity.CENTER })
        card.addView(text("Zapisz obecny układ", 16f, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(0, dp(6), 0, dp(4))
        })
        card.addView(text(
            if (c.profiles.isEmpty()) "Ułóż okna na tym komputerze i stuknij - to będzie pierwszy profil"
            else "Ułóż okna na tym komputerze i stuknij",
            12f, C.MUTED
        ).apply { gravity = Gravity.CENTER })
        return card
    }

    /** Uruchamia profil tylko na jego komputerze. */
    private fun runProfile(c: Computer, p: Profile) {
        if (isBusy(c)) return
        val key = runKey(c, p)
        running += key
        root.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
        setComputerStatus(c, parseColorOr(p.color, C.ACCENT), "Uruchamiam: ${p.name}…")
        fillGrid(c)

        bg({ c.api.run(p.id) }) { r ->
            running -= key
            if (c !in computers) return@bg
            fillGrid(c)
            c.logTitle = "Ostatnie uruchomienie: ${p.name}"
            r.onSuccess { res ->
                setComputerStatus(c, if (res.ok) C.OK else C.WARN,
                    if (res.ok) "Gotowe: ${p.name}" else "Gotowe z błędami: ${p.name}", sticky = true)
                c.logLines = res.log.flatMap { s ->
                    listOf(LogLine((if (s.ok) "✅  " else "❌  ") + s.step)) +
                        listOfNotNull(s.error?.let { LogLine(it, C.ERR, 12f, indent = true) })
                }
                root.performHapticFeedback(
                    if (res.ok) HapticFeedbackConstants.VIRTUAL_KEY else HapticFeedbackConstants.LONG_PRESS
                )
            }.onFailure { e ->
                setComputerStatus(c, C.ERR, friendlyError(e), sticky = true)
                c.logLines = listOf(LogLine("❌  " + friendlyError(e), C.ERR))
                root.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
            }
            renderLog(c)
        }
    }

    // ------------------------------------------------------------------ stan komputera

    private fun formatUptime(sec: Long): String {
        val d = sec / 86_400
        val h = (sec % 86_400) / 3_600
        val m = (sec % 3_600) / 60
        return when {
            d > 0 -> "$d d $h h"
            h > 0 -> "$h h $m min"
            else -> "$m min"
        }
    }

    private fun renderStats(c: Computer) {
        val v = panes[c.key]?.stats ?: return
        val st = c.stats
        if (!c.statsSupported || st == null) {
            v.visibility = View.GONE
            return
        }
        val parts = ArrayList<String>()
        st.cpu?.let { parts += "CPU $it%" }
        st.ram?.let { parts += "RAM $it%" + (st.ramTotalGb?.let { t -> " z $t GB" } ?: "") }
        st.battery?.let { parts += "🔋 ${it.percent}%" + if (it.charging) " ⚡" else "" }
        st.diskFreeGb?.let { parts += "💾 $it GB wolne" }
        st.uptimeS?.let { parts += "⏱ ${formatUptime(it)}" }
        v.text = parts.joinToString("   ·   ")
        val warn = (st.cpu ?: 0) >= 85 || (st.ram ?: 0) >= 90 || (st.diskFreeGb ?: 999) < 10 ||
            st.battery?.let { it.percent < 20 && !it.charging } == true
        v.setTextColor(if (warn) C.WARN else C.MUTED)
        v.visibility = View.VISIBLE
    }

    private fun refreshStats(c: Computer) {
        if (!c.statsSupported) return
        bg({ c.api.stats() }) { r ->
            if (c !in computers) return@bg
            r.onSuccess {
                c.stats = it
                renderStats(c)
            }.onFailure { e ->
                if (e is ApiException && e.code == 404) {
                    c.statsSupported = false
                    renderStats(c)
                }
            }
        }
    }

    // ------------------------------------------------------------------ szybkie akcje

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()

    private fun quickActionsRow(c: Computer): View {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(10), dp(8), dp(10), dp(8))
        }
        fun chip(label: String, onClick: () -> Unit) = text(label, 14f).apply {
            background = rounded(C.CARD2, 99, C.LINE)
            foreground = ripple(99)
            setPadding(dp(14), dp(9), dp(14), dp(9))
            isClickable = true
            setOnClickListener {
                performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                onClick()
            }
        }
        val chips = listOf(
            chip("🔒 Zablokuj") { quick(c, "lock", "🔒 Zablokowano „${c.name}”") },
            chip("🌙 Wygaś ekran") { quick(c, "display_off", "🌙 Ekran „${c.name}” wygaszony") },
            chip("😴 Uśpij") {
                AlertDialog.Builder(this)
                    .setTitle("Uśpić „${c.name}”?")
                    .setMessage("Komputer przejdzie w stan uśpienia. Tablet straci z nim połączenie, " +
                        "dopóki go nie wybudzisz (klawiszem albo otwierając klapę).")
                    .setNegativeButton("Anuluj", null)
                    .setPositiveButton("Uśpij") { _, _ -> quick(c, "sleep", "😴 Usypiam „${c.name}”…") }
                    .show()
            },
            chip("📸 Zrzut ekranu") { takeScreenshot(c) },
            chip("📤 Wyślij schowek") { sendClipboard(c) },
            chip("📥 Pobierz schowek") { fetchClipboard(c) },
        )
        chips.forEachIndexed { i, ch ->
            row.addView(ch, lp(WRAP, WRAP).apply { if (i > 0) leftMargin = dp(8) })
        }
        return android.widget.HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            addView(row)
        }
    }

    private fun quick(c: Computer, action: String, okMessage: String) {
        bg({ c.api.action(action) }) { r ->
            r.onSuccess { toast(okMessage) }
                .onFailure { e -> toast(actionError(e)) }
        }
    }

    private fun actionError(e: Throwable): String =
        if (e is ApiException && e.code == 404) "Zaktualizuj server.py na tym komputerze" else "❌ " + friendlyError(e)

    private fun preview(t: String) = t.trim().replace(Regex("\\s+"), " ").let { if (it.length > 60) it.take(60) + "…" else it }

    private fun sendClipboard(c: Computer) {
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
        val text = cm.primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this)?.toString()
        if (text.isNullOrEmpty()) {
            toast("Schowek tabletu jest pusty - skopiuj najpierw jakiś tekst")
            return
        }
        bg({ c.api.action("clipboard_set", text) }) { r ->
            r.onSuccess { toast("📤 Wysłano do „${c.name}”: ${preview(text)}") }
                .onFailure { e -> toast(actionError(e)) }
        }
    }

    private fun fetchClipboard(c: Computer) {
        bg({ c.api.action("clipboard_get") ?: "" }) { r ->
            r.onSuccess { text ->
                if (text.isEmpty()) {
                    toast("Schowek na „${c.name}” jest pusty (albo nie zawiera tekstu)")
                } else {
                    val cm = getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                    cm.setPrimaryClip(android.content.ClipData.newPlainText("Desk Remote", text))
                    toast("📥 Skopiowano z „${c.name}”: ${preview(text)}")
                }
            }.onFailure { e -> toast(actionError(e)) }
        }
    }

    private fun takeScreenshot(c: Computer) {
        toast("📸 Robię zrzut ekranu „${c.name}”…")
        bg({
            val bytes = c.api.screenshot()
            val bmp = android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                ?: throw ApiException(0, "Nie udało się odczytać obrazu")
            bytes to bmp
        }) { r ->
            r.onSuccess { (bytes, bmp) -> showScreenshot(c, bytes, bmp) }
                .onFailure { e -> toast(actionError(e)) }
        }
    }

    private fun showScreenshot(c: Computer, bytes: ByteArray, bmp: android.graphics.Bitmap) {
        val dialog = android.app.Dialog(this, android.R.style.Theme_Black_NoTitleBar_Fullscreen)
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xFF000000.toInt())
        }
        box.addView(android.widget.ImageView(this).apply {
            setImageBitmap(bmp)
            scaleType = android.widget.ImageView.ScaleType.FIT_CENTER
            setOnClickListener { dialog.dismiss() }
        }, lp(MATCH, 0, 1f))
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(10), dp(16), dp(16))
        }
        bar.addView(text("${label(c)}  ·  ${bmp.width}×${bmp.height}", 14f, C.MUTED), lp(0, WRAP, 1f))
        bar.addView(iconButton("⟳") {
            dialog.dismiss()
            takeScreenshot(c)
        }, lp(WRAP, WRAP).apply { rightMargin = dp(8) })
        if (Build.VERSION.SDK_INT >= 29) {
            bar.addView(primaryButton("Zapisz w galerii") { saveToGallery(c, bytes) },
                lp(WRAP, WRAP).apply { rightMargin = dp(8) })
        }
        bar.addView(iconButton("✕") { dialog.dismiss() }, lp(WRAP, WRAP))
        box.addView(bar, lp(MATCH, WRAP))
        dialog.setContentView(box)
        dialog.show()
    }

    private fun saveToGallery(c: Computer, bytes: ByteArray) {
        if (Build.VERSION.SDK_INT < 29) return
        val png = bytes.size > 3 && bytes[0] == 0x89.toByte() && bytes[1] == 'P'.code.toByte()
        val stamp = java.text.SimpleDateFormat("yyyy-MM-dd_HH-mm-ss", java.util.Locale.US).format(java.util.Date())
        val safeName = c.name.replace(Regex("[^A-Za-z0-9_-]"), "_")
        val values = android.content.ContentValues().apply {
            put(android.provider.MediaStore.Images.Media.DISPLAY_NAME, "DeskRemote_${safeName}_$stamp." + if (png) "png" else "jpg")
            put(android.provider.MediaStore.Images.Media.MIME_TYPE, if (png) "image/png" else "image/jpeg")
            put(android.provider.MediaStore.Images.Media.RELATIVE_PATH, android.os.Environment.DIRECTORY_PICTURES + "/Desk Remote")
        }
        runCatching {
            val uri = contentResolver.insert(android.provider.MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
                ?: error("brak dostępu do galerii")
            contentResolver.openOutputStream(uri)?.use { it.write(bytes) } ?: error("nie można zapisać pliku")
        }.onSuccess { toast("Zapisano w Galerii: Obrazy / Desk Remote") }
            .onFailure { toast("Nie udało się zapisać: ${it.message}") }
    }

    // ------------------------------------------------------------------ muzyka i głośność

    private fun mediaBar(c: Computer): Pair<View, MediaViews> {
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(10), dp(14), dp(12))
            setBackgroundColor(C.CARD2)
        }
        val track = text("", 13f, C.MUTED).apply {
            isSingleLine = true
            ellipsize = android.text.TextUtils.TruncateAt.END
            setPadding(dp(2), 0, 0, dp(8))
        }
        bar.addView(track, lp(MATCH, WRAP))

        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        fun btn(label: String, action: String) = iconButton(label) { mediaAction(c, action) }.apply {
            minWidth = dp(46)
            minHeight = dp(44)
            setPadding(dp(8), dp(4), dp(8), dp(4))
        }
        row.addView(btn("⏮", "prev"), lp(WRAP, WRAP).apply { rightMargin = dp(6) })
        val play = btn("⏯", "playpause")
        row.addView(play, lp(WRAP, WRAP).apply { rightMargin = dp(6) })
        row.addView(btn("⏭", "next"), lp(WRAP, WRAP).apply { rightMargin = dp(14) })
        val mute = btn("🔊", "mute")
        row.addView(mute, lp(WRAP, WRAP))

        val volText = text("–", 13f, C.MUTED).apply {
            gravity = Gravity.END or Gravity.CENTER_VERTICAL
            minWidth = dp(40)
        }
        val seek = SeekBar(this).apply {
            max = 100
            progressTintList = ColorStateList.valueOf(C.ACCENT)
            thumbTintList = ColorStateList.valueOf(C.ACCENT)
            progressBackgroundTintList = ColorStateList.valueOf(C.LINE)
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                private val send = Runnable { mediaAction(c, "set_volume", progress, quiet = true) }
                override fun onProgressChanged(sb: SeekBar, value: Int, fromUser: Boolean) {
                    if (!fromUser) return
                    volText.text = "$value%"
                    main.removeCallbacks(send)
                    main.postDelayed(send, 150)  // nie zasypujemy komputera zapytaniami podczas przesuwania
                }
                override fun onStartTrackingTouch(sb: SeekBar) {
                    c.draggingVolume = true
                }
                override fun onStopTrackingTouch(sb: SeekBar) {
                    c.draggingVolume = false
                    main.removeCallbacks(send)
                    mediaAction(c, "set_volume", sb.progress, quiet = true)
                }
            })
        }
        row.addView(seek, lp(0, WRAP, 1f))
        row.addView(volText, lp(WRAP, WRAP))
        bar.addView(row, lp(MATCH, WRAP))
        return bar to MediaViews(track, row, play, mute, seek, volText)
    }

    private fun renderMedia(c: Computer) {
        val v = panes[c.key]?.media ?: return
        if (!c.mediaSupported) {
            v.track.text = "Zaktualizuj server.py na tym komputerze, aby sterować muzyką"
            v.controls.visibility = View.GONE
            return
        }
        v.controls.visibility = View.VISIBLE
        val m = c.media
        if (m == null) {
            v.track.text = "♪  Łączenie…"
            return
        }
        val t = m.track
        v.track.text = when {
            t == null -> "♪  Przyciski działają z każdym odtwarzaczem (Spotify, Muzyka, YouTube…)"
            t.title.isBlank() -> "♪  ${t.app}: wstrzymane"
            else -> "♪  ${t.title}" + (if (t.artist.isNotBlank()) "  —  ${t.artist}" else "") +
                (if (t.app.isNotBlank()) "   ·  ${t.app}" else "")
        }
        v.track.setTextColor(if (t?.playing == true) C.TEXT else C.MUTED)
        v.play.text = when (t?.playing) {
            true -> "⏸"
            false -> "▶"
            null -> "⏯"
        }
        v.mute.text = if (m.muted || m.volume == 0) "🔇" else if (m.volume < 40) "🔉" else "🔊"
        if (!c.draggingVolume) {
            v.seek.progress = m.volume
            v.volText.text = if (m.muted) "wycisz." else "${m.volume}%"
        }
        v.seek.alpha = if (m.muted) 0.5f else 1f
    }

    private fun refreshMedia(c: Computer) {
        if (!c.mediaSupported || c.draggingVolume) return
        bg({ c.api.media() }) { r ->
            if (c !in computers) return@bg
            r.onSuccess { m ->
                c.media = m
                renderMedia(c)
            }.onFailure { e ->
                if (e is ApiException && e.code == 404) {
                    c.mediaSupported = false  // stara wersja serwera
                    renderMedia(c)
                }
            }
        }
    }

    private fun mediaAction(c: Computer, action: String, value: Int? = null, quiet: Boolean = false) {
        if (!quiet) root.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
        bg({ c.api.mediaAction(action, value) }) { r ->
            if (c !in computers) return@bg
            r.onSuccess { m ->
                c.media = m
                renderMedia(c)
            }.onFailure { e ->
                if (e is ApiException && e.code == 404) {
                    c.mediaSupported = false
                    renderMedia(c)
                } else {
                    setComputerStatus(c, C.ERR, friendlyError(e))
                }
            }
        }
    }

    // ------------------------------------------------------------------ ustawienia

    private fun applyKeepScreenOn() {
        if (prefs.getBoolean("keepScreenOn", false)) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    private fun showSettings() {
        val keepOn = prefs.getBoolean("keepScreenOn", false)
        val items = arrayOf(
            (if (keepOn) "☑" else "☐") + "  Nie wygaszaj ekranu tabletu",
            "⟳  Odśwież wszystkie komputery",
            "＋  Dodaj komputer",
        )
        AlertDialog.Builder(this)
            .setTitle("Ustawienia")
            .setItems(items) { _, which ->
                when (which) {
                    0 -> {
                        prefs.edit().putBoolean("keepScreenOn", !keepOn).apply()
                        applyKeepScreenOn()
                    }
                    1 -> refreshAll(quiet = false)
                    2 -> showConnect()
                }
            }
            .show()
    }

    private fun showComputerMenu(c: Computer) {
        AlertDialog.Builder(this)
            .setTitle("${label(c)}  ·  ${c.api.host}")
            .setItems(arrayOf(
                "⟳  Odśwież profile",
                "💾  Zapisz obecny układ okien jako profil",
                "🔗  Połącz ponownie (nowe parowanie)",
                "🗑  Usuń ten komputer z tabletu",
            )) { _, which ->
                when (which) {
                    0 -> refresh(c, quiet = false)
                    1 -> showCaptureDialog(c)
                    2 -> connectTo(c.api.host, c.api.port, c.name, null) { msg, color ->
                        setComputerStatus(c, color, msg, sticky = true)
                    }
                    3 -> AlertDialog.Builder(this)
                        .setTitle("Usunąć „${c.name}”?")
                        .setMessage("Tablet zapomni ten komputer. Profile na komputerze zostają bez zmian - " +
                            "możesz go później dodać ponownie.")
                        .setNegativeButton("Anuluj", null)
                        .setPositiveButton("Usuń") { _, _ ->
                            computers.remove(c)
                            saveComputers()
                            if (computers.isEmpty()) showConnect() else renderAll()
                        }
                        .show()
                }
            }
            .show()
    }

    // ------------------------------------------------------------------ zapisywanie układu

    private val iconChoices = listOf("💼", "🎯", "🎥", "💻", "🎨", "📚", "🎵", "🎮", "📈", "✉️", "🧪", "🏠")

    private fun showCaptureDialog(c: Computer) {
        var chosenIcon = iconChoices.first()

        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(24), dp(8), dp(24), 0)
        }
        box.addView(text(
            "Zapiszę okna, które są teraz widoczne na ekranie komputera „${c.name}”: ich programy, pozycje i kolejność.",
            14f, C.MUTED
        ).apply { setPadding(0, 0, 0, dp(14)) })
        val name = input("Nazwa profilu, np. Work").apply {
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
        }
        box.addView(name, lp(MATCH, WRAP))

        box.addView(text("Ikona", 13f, C.MUTED, bold = true).apply { setPadding(0, dp(16), 0, dp(8)) })
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val chips = ArrayList<TextView>()
        fun highlight() = chips.forEach { ch ->
            ch.background = if (ch.text == chosenIcon) rounded(0x333B82F6, 12, C.ACCENT) else rounded(C.CARD, 12, C.LINE)
        }
        for (ic in iconChoices) {
            val chip = text(ic, 24f).apply {
                gravity = Gravity.CENTER
                isClickable = true
                setOnClickListener {
                    chosenIcon = ic
                    highlight()
                }
            }
            chips += chip
            row.addView(chip, lp(dp(52), dp(52)).apply { rightMargin = dp(8) })
        }
        highlight()
        box.addView(android.widget.HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            addView(row)
        })

        AlertDialog.Builder(this)
            .setTitle("Zapisz układ: ${label(c)}")
            .setView(box)
            .setNegativeButton("Anuluj", null)
            .setPositiveButton("Zapisz") { _, _ ->
                doCapture(c, name.text.toString().trim().ifEmpty { "Nowy profil" }, chosenIcon, null)
            }
            .show()
        name.requestFocus()
    }

    private fun showProfileMenu(c: Computer, p: Profile) {
        AlertDialog.Builder(this)
            .setTitle("${p.icon}  ${p.name}  ·  ${label(c)}")
            .setItems(arrayOf(
                "▶  Uruchom",
                "💾  Nadpisz obecnym układem okien",
                "🗑  Usuń profil",
            )) { _, which ->
                when (which) {
                    0 -> runProfile(c, p)
                    1 -> AlertDialog.Builder(this)
                        .setTitle("Nadpisać „${p.name}”?")
                        .setMessage("Kroki tego profilu zostaną zastąpione oknami widocznymi teraz na „${c.name}”. " +
                            "Kopia poprzedniej wersji trafi do profiles.json.bak.")
                        .setNegativeButton("Anuluj", null)
                        .setPositiveButton("Nadpisz") { _, _ -> doCapture(c, null, null, p.id) }
                        .show()
                    2 -> AlertDialog.Builder(this)
                        .setTitle("Usunąć „${p.name}”?")
                        .setMessage("Profil zniknie z „${c.name}”. Kopia trafi do profiles.json.bak na komputerze.")
                        .setNegativeButton("Anuluj", null)
                        .setPositiveButton("Usuń") { _, _ -> doDelete(c, p) }
                        .show()
                }
            }
            .show()
    }

    private fun doCapture(c: Computer, name: String?, icon: String?, overwriteId: String?) {
        setComputerStatus(c, C.WARN, "Odczytuję okna…")
        bg({ c.api.capture(name, icon, overwriteId) }) { r ->
            r.onSuccess { p ->
                setComputerStatus(c, C.OK, "Zapisano: ${p.name}", sticky = true)
                c.logTitle = "Zapisano profil „${p.name}” (${p.description.removePrefix("Zapisany układ: ")})"
                c.logLines = p.apps.mapIndexed { i, app -> LogLine("${i + 1}.  $app") } +
                    LogLine("Kolejność: od spodu do wierzchu. Szczegóły możesz poprawić w profiles.json.", C.MUTED, 12f)
                renderLog(c)
                root.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                refresh(c, quiet = false)
            }.onFailure { e -> setComputerStatus(c, C.ERR, friendlyError(e), sticky = true) }
        }
    }

    private fun doDelete(c: Computer, p: Profile) {
        bg({ c.api.delete(p.id) }) { r ->
            r.onSuccess {
                setComputerStatus(c, C.OK, "Usunięto: ${p.name}", sticky = true)
                refresh(c, quiet = false)
            }.onFailure { e -> setComputerStatus(c, C.ERR, friendlyError(e), sticky = true) }
        }
    }
}
