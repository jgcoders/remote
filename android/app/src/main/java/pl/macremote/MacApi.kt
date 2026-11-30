package pl.macremote

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

data class Profile(
    val id: String,
    val name: String,
    val icon: String,
    val color: String,
    val description: String,
    val apps: List<String>,
)

data class StepResult(val step: String, val ok: Boolean, val error: String?)

data class RunResult(val ok: Boolean, val log: List<StepResult>)

/** os: "mac" albo "windows" */
data class ServerInfo(val name: String, val os: String)

class ApiException(val code: Int, message: String) : Exception(message)

/** Klient HTTP serwera server.py działającego na komputerze (macOS lub Windows). Wywoływać poza wątkiem UI. */
class MacApi(val host: String, val port: Int, val token: String) {

    private val base: String
        get() = if (host.contains(':')) "http://[$host]:$port" else "http://$host:$port"

    private fun request(method: String, path: String, body: String? = null, readTimeoutMs: Int = 10_000): String {
        val conn = URL(base + path).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.connectTimeout = 4_000
            conn.readTimeout = readTimeoutMs
            conn.setRequestProperty("X-Token", token)
            if (method == "POST") {
                val bytes = (body ?: "").toByteArray()
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.setFixedLengthStreamingMode(bytes.size)
                conn.outputStream.use { it.write(bytes) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            if (code !in 200..299) {
                val msg = runCatching { JSONObject(text).optString("error") }.getOrNull()
                throw ApiException(code, if (msg.isNullOrEmpty()) "HTTP $code" else msg)
            }
            return text
        } finally {
            conn.disconnect()
        }
    }

    /** Nazwa i system komputera - nie wymaga tokenu, służy też do sprawdzenia, czy to nasz serwer. */
    fun info(): ServerInfo {
        val o = JSONObject(request("GET", "/api/info", readTimeoutMs = 4_000))
        if (o.optString("app") != "mac-remote") throw ApiException(0, "To nie jest serwer Desk Remote")
        return ServerInfo(o.optString("name", host), o.optString("os", "mac"))
    }

    /** Prosi komputer o zgodę (okienko na komputerze). Zwraca token po kliknięciu „Pozwól”. */
    fun pair(deviceName: String): String {
        val body = JSONObject().put("device", deviceName).toString()
        val o = JSONObject(request("POST", "/api/pair", body, readTimeoutMs = 80_000))
        return o.getString("token")
    }

    fun profiles(): List<Profile> {
        val arr = JSONArray(request("GET", "/api/profiles"))
        return (0 until arr.length()).map { parseProfile(arr.getJSONObject(it)) }
    }

    /**
     * Zapisuje obecny układ okien na komputerze jako profil.
     * [overwriteId] != null - nadpisuje istniejący profil zamiast tworzyć nowy.
     */
    fun capture(name: String?, icon: String?, overwriteId: String? = null): Profile {
        val body = JSONObject()
        if (!name.isNullOrBlank()) body.put("name", name)
        if (!icon.isNullOrBlank()) body.put("icon", icon)
        if (overwriteId != null) body.put("overwrite", overwriteId)
        val o = JSONObject(request("POST", "/api/capture", body.toString(), readTimeoutMs = 30_000))
        return parseProfile(o.getJSONObject("profile"))
    }

    fun delete(profileId: String) {
        request("DELETE", "/api/profiles/" + encode(profileId))
    }

    private fun encode(s: String) = java.net.URLEncoder.encode(s, "UTF-8").replace("+", "%20")

    private fun parseProfile(o: JSONObject): Profile {
        val apps = o.optJSONArray("apps") ?: JSONArray()
        return Profile(
            id = o.getString("id"),
            name = o.optString("name", o.getString("id")),
            icon = o.optString("icon", ""),
            color = o.optString("color", ""),
            description = o.optString("description", ""),
            apps = (0 until apps.length()).map { apps.getString(it) },
        )
    }

    fun run(profileId: String): RunResult {
        val path = "/api/run/" + encode(profileId)
        val o = JSONObject(request("POST", path, readTimeoutMs = 120_000))
        val log = o.optJSONArray("log") ?: JSONArray()
        return RunResult(
            ok = o.optBoolean("ok"),
            log = (0 until log.length()).map { i ->
                val s = log.getJSONObject(i)
                StepResult(s.optString("step"), s.optBoolean("ok"), s.optString("error").ifEmpty { null })
            },
        )
    }
}
