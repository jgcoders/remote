package pl.macremote

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException

/** os: "mac", "windows" albo "" (nieznany) */
data class FoundMac(val name: String, val host: String, val port: Int, val os: String = "")

/**
 * Szuka komputerów z uruchomionym server.py w sieci Wi-Fi na dwa sposoby:
 *  - Bonjour / mDNS (usługa _macremote._tcp) - ogłasza się Mac,
 *  - rozgłoszenie UDP "DESKREMOTE?" na porcie 8765 - odpowiada Mac i Windows.
 * Wyniki przekazuje na wątek UI.
 */
class MacDiscovery(context: Context, private val onChange: (List<FoundMac>) -> Unit) {

    private val nsd = context.getSystemService(Context.NSD_SERVICE) as NsdManager
    private val wifi = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
    private val main = Handler(Looper.getMainLooper())

    // klucz "host:port" - ten sam komputer znaleziony dwiema metodami pokazujemy raz
    private val found = LinkedHashMap<String, FoundMac>()
    private val nsdKeys = HashMap<String, String>() // nazwa usługi Bonjour -> klucz
    private val queue = ArrayDeque<NsdServiceInfo>()
    private var resolving = false
    private var listener: NsdManager.DiscoveryListener? = null
    private var multicastLock: WifiManager.MulticastLock? = null
    @Volatile private var running = false
    private var udpThread: Thread? = null

    fun start() {
        if (running) return
        running = true
        multicastLock = wifi.createMulticastLock("deskremote").apply {
            setReferenceCounted(false)
            runCatching { acquire() }
        }
        startNsd()
        startUdp()
    }

    fun stop() {
        running = false
        listener?.let { runCatching { nsd.stopServiceDiscovery(it) } }
        listener = null
        queue.clear()
        udpThread?.interrupt()
        udpThread = null
        runCatching { multicastLock?.release() }
        multicastLock = null
    }

    private fun publish() = onChange(found.values.toList())

    private fun add(mac: FoundMac): String {
        val key = "${mac.host}:${mac.port}"
        val old = found[key]
        // Wynik z UDP zna system - nie nadpisujemy go wynikiem bez tej informacji
        val merged = if (old != null && mac.os.isEmpty()) mac.copy(os = old.os) else mac
        if (old != merged) {
            found[key] = merged
            publish()
        }
        return key
    }

    // ------------------------------------------------------------------ Bonjour

    private fun startNsd() {
        val l = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(serviceType: String) {}
            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
                main.post { listener = null }
            }
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}

            override fun onServiceFound(info: NsdServiceInfo) {
                main.post { enqueue(info) }
            }

            override fun onServiceLost(info: NsdServiceInfo) {
                main.post {
                    val key = nsdKeys.remove(info.serviceName)
                    if (key != null && found.remove(key) != null) publish()
                }
            }
        }
        listener = l
        runCatching { nsd.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, l) }
            .onFailure { listener = null }
    }

    // NsdManager.resolveService obsługuje tylko jedno rozwiązywanie naraz - stąd kolejka.
    private fun enqueue(info: NsdServiceInfo) {
        queue.addLast(info)
        resolveNext()
    }

    @Suppress("DEPRECATION")
    private fun resolveNext() {
        if (resolving || listener == null) return
        val next = queue.removeFirstOrNull() ?: return
        resolving = true
        nsd.resolveService(next, object : NsdManager.ResolveListener {
            override fun onResolveFailed(info: NsdServiceInfo, errorCode: Int) {
                main.post {
                    resolving = false
                    resolveNext()
                }
            }

            override fun onServiceResolved(info: NsdServiceInfo) {
                // Serwer dopisuje swój adres IPv4 w rekordzie TXT ("ip") - najpewniejsza opcja.
                val attrs = info.attributes
                val txtIp = attrs["ip"]?.let { String(it) }?.takeIf { it.isNotBlank() }
                val os = attrs["os"]?.let { String(it) } ?: "mac"
                val addr = info.host
                val host = txtIp
                    ?: (addr as? Inet4Address)?.hostAddress
                    ?: addr?.hostAddress?.substringBefore('%')
                main.post {
                    resolving = false
                    if (host != null && running) {
                        nsdKeys[info.serviceName] = add(FoundMac(info.serviceName, host, info.port, os))
                    }
                    resolveNext()
                }
            }
        })
    }

    // ------------------------------------------------------------------ UDP (Mac i Windows)

    private fun startUdp() {
        udpThread = Thread {
            val msg = MAGIC.toByteArray()
            val buf = ByteArray(2048)
            runCatching {
                DatagramSocket().use { sock ->
                    sock.broadcast = true
                    sock.soTimeout = 500
                    while (running) {
                        for (addr in broadcastAddresses()) {
                            runCatching { sock.send(DatagramPacket(msg, msg.size, addr, DEFAULT_PORT)) }
                        }
                        val until = System.currentTimeMillis() + 3_000
                        while (running && System.currentTimeMillis() < until) {
                            val pkt = DatagramPacket(buf, buf.size)
                            try {
                                sock.receive(pkt)
                            } catch (e: SocketTimeoutException) {
                                continue
                            }
                            val o = runCatching { JSONObject(String(pkt.data, 0, pkt.length, Charsets.UTF_8)) }
                                .getOrNull() ?: continue
                            if (o.optString("app") != "mac-remote") continue
                            val host = pkt.address?.hostAddress ?: continue
                            val mac = FoundMac(o.optString("name", host), host,
                                o.optInt("port", DEFAULT_PORT), o.optString("os", ""))
                            main.post { if (running) add(mac) }
                        }
                    }
                }
            }
        }.apply {
            isDaemon = true
            name = "deskremote-udp"
            start()
        }
    }

    /** 255.255.255.255 + adresy rozgłoszeniowe aktywnych sieci (np. 192.168.1.255). */
    private fun broadcastAddresses(): List<InetAddress> {
        val out = LinkedHashSet<InetAddress>()
        runCatching { out += InetAddress.getByName("255.255.255.255") }
        runCatching {
            for (ni in NetworkInterface.getNetworkInterfaces()) {
                if (!ni.isUp || ni.isLoopback) continue
                for (ia in ni.interfaceAddresses) {
                    ia.broadcast?.let { out += it }
                }
            }
        }
        return out.toList()
    }

    companion object {
        const val SERVICE_TYPE = "_macremote._tcp."
        const val MAGIC = "DESKREMOTE?"
        const val DEFAULT_PORT = 8765
    }
}
