package dev.action5.workbench

import android.app.Activity
import android.app.AlertDialog
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Color
import android.hardware.usb.UsbDevice
import android.Manifest
import android.content.pm.PackageManager
import android.hardware.usb.UsbManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.JsPromptResult
import android.webkit.JsResult
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import java.io.File

/**
 * The only Activity in the Action 5 Workbench Android shell.
 *
 * It owns the loopback HTTP server (via [WorkbenchServer]), renders the shared
 * `workbench/web` frontend in a WebView and keeps the USB view of the camera up
 * to date.  CP3 adds a read-only EDL session ([AndroidEdlReadRunner]: Sahara
 * loader upload, Firehose UFS configure, GPT/ABL/devinfo backup, reset) through
 * `POST /api/edl/read` and the explicit CP4 write session.  CP5 adds the native
 * ADB client ([AndroidAdbRunner]) used for post-Root acceptance
 * (`POST /api/adb/verify`) and, since CP5B, for the package lifecycle
 * (`/api/state`, `/api/plan`, `/api/apply`, import/engineering/recover): the App
 * is the USB host, so the camera's `adbd` is reached over USB bulk transfer
 * instead of a desktop adb binary.  No phone settings are touched and no camera
 * partition is written by any package route.
 */
class MainActivity : Activity() {

    private lateinit var usbMonitor: UsbMonitor
    private var server: WorkbenchServer? = null
    private var webView: WebView? = null
    private var fileChooserCallback: ValueCallback<Array<Uri>>? = null
    private var receiverRegistered = false

    private val usbReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            val received = intent ?: return
            val action = received.action ?: return
            when (action) {
                UsbManager.ACTION_USB_DEVICE_DETACHED ->
                    usbDeviceExtra(received)?.let { device -> usbMonitor.forgetDevice(device.deviceId) }
                UsbManager.ACTION_USB_DEVICE_ATTACHED,
                UsbMonitor.ACTION_USB_PERMISSION,
                -> Unit
                else -> return
            }
            if (::usbMonitor.isInitialized) usbMonitor.refresh()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // The workbench may sit on screen for a long write/read session.
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        usbMonitor = UsbMonitor(this)
        registerUsbReceiver()
        requestLegacyDownloadsPermission()
        startWorkbench()
    }

    private fun requestLegacyDownloadsPermission() {
        if (Build.VERSION.SDK_INT > Build.VERSION_CODES.P) return
        if (checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) ==
            PackageManager.PERMISSION_GRANTED
        ) return
        requestPermissions(arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE), LEGACY_STORAGE_REQUEST)
    }

    private fun startWorkbench() {
        val diagnosticsBase = getExternalFilesDir(null) ?: filesDir
        // The Qualcomm-signed Firehose loader is copied into the APK by
        // build.sh for this local CP3 PoC only.  When it is absent the EDL
        // route returns a readable "loader missing" error instead of failing
        // the whole app.
        val loaderProvider: () -> ByteArray? = {
            try {
                assets.open(AndroidEdlReadRunner.LOADER_ASSET).use { it.readBytes() }
            } catch (error: Exception) {
                Log.w(TAG, "APK 内缺少 Firehose loader: ${AndroidEdlReadRunner.LOADER_ASSET}", error)
                null
            }
        }
        val packages = runCatching { AndroidPackageRuntime.create(this, usbMonitor) }
            .onFailure { error ->
                Log.e(TAG, "CP5B 扩展包服务初始化失败；包管理路由将返回可读错误", error)
            }
            .getOrNull()
        val cloud = packages?.let { service ->
            runCatching {
                val profile = TargetProfile.parse(assets.open("a5-host/target-profile.json").use { it.readBytes() })
                CloudSource(
                    profile = profile,
                    publicKeyPem = assets.open("a5-host/capability-release-public.pem").use { it.readBytes() },
                    cacheDir = File(filesDir, "cloud"),
                    packageApi = service,
                )
            }.onFailure { error ->
                Log.e(TAG, "0.5 在线能力包服务初始化失败；在线目录路由将返回可读错误", error)
            }.getOrNull()
        }
        val workbench = WorkbenchServer(
            assets = WorkbenchServer.Assets { path -> assets.open(path).use { it.readBytes() } },
            usbDevices = usbMonitor,
            diagnosticsDirectory = File(diagnosticsBase, "diagnostics"),
            diagnosticsExport = { name, text ->
                PublicDownloads.saveText(this, "diagnostics", name, text).displayPath
            },
            edlRead = AndroidEdlReadRunner(this, usbMonitor, loaderProvider),
            edlWrite = AndroidEdlWriteRunner(
                this,
                usbMonitor,
                loaderProvider,
            ),
            // CP5A: Root acceptance over the camera's engineering adbd.  The
            // runner only runs the fixed read-only commands in AdbRootVerification.
            adbVerify = AndroidAdbRunner(this, usbMonitor),
            // CP5B: package lifecycle over the same ADB client (sync push +
            // fixed remote commands + receipt polling).  A broken/missing asset
            // set disables only these routes with a readable error; the rest of
            // the workbench (including CP5A verification) keeps working.
            packages = packages,
            cloud = cloud,
            // CP5B: software display wake for the camera AOD safety gate.
            displayWake = AndroidDisplayWake(this, usbMonitor),
        ) {
            runOnUiThread { finishAffinity() }
        }
        try {
            val boundPort = workbench.start()
            server = workbench
            // Device-side debugging hook: `adb logcat -d | grep A5_WORKBENCH_URL`
            // gives the loopback port for `adb forward` + curl checks.
            Log.i(TAG, "A5_WORKBENCH_URL=http://127.0.0.1:$boundPort/")
            val view = buildWebView()
            webView = view
            setContentView(view)
            view.loadUrl("http://127.0.0.1:$boundPort/")
        } catch (error: Exception) {
            Log.e(TAG, "Unable to start the Workbench loopback server", error)
            workbench.stop()
            showStartupError(error)
        }
    }

    // ------------------------------------------------------------------ WebView

    private fun buildWebView(): WebView = WebView(this).apply {
        setBackgroundColor(Color.WHITE)
        layoutParams = ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.MATCH_PARENT,
        )
        settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            // The page is a local bundle: no file/content URL access is needed.
            allowFileAccess = false
            allowContentAccess = false
            javaScriptCanOpenWindowsAutomatically = false
            mediaPlaybackRequiresUserGesture = true
            setSupportMultipleWindows(false)
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            cacheMode = WebSettings.LOAD_NO_CACHE
        }
        webViewClient = WorkbenchWebViewClient()
        webChromeClient = WorkbenchWebChromeClient()
        WebView.setWebContentsDebuggingEnabled(false)
    }

    private fun isWorkbenchUrl(uri: Uri?): Boolean {
        val boundPort = server?.port ?: return false
        return uri != null &&
            uri.scheme == "http" &&
            uri.host == "127.0.0.1" &&
            uri.port == boundPort
    }

    private inner class WorkbenchWebViewClient : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (isWorkbenchUrl(request.url)) return false
            Toast.makeText(this@MainActivity, "已阻止页面跳转到工作台之外的地址。", Toast.LENGTH_SHORT).show()
            return true
        }
    }

    private inner class WorkbenchWebChromeClient : WebChromeClient() {
        // The shared page uses window.confirm() for exit and diagnostics; without
        // a WebChromeClient Android silently drops those dialogs.
        override fun onJsAlert(view: WebView, url: String, message: String, result: JsResult): Boolean {
            AlertDialog.Builder(this@MainActivity)
                .setMessage(message)
                .setPositiveButton(android.R.string.ok) { _, _ -> result.confirm() }
                .setOnCancelListener { result.cancel() }
                .show()
            return true
        }

        override fun onJsConfirm(view: WebView, url: String, message: String, result: JsResult): Boolean {
            AlertDialog.Builder(this@MainActivity)
                .setMessage(message)
                .setPositiveButton(android.R.string.ok) { _, _ -> result.confirm() }
                .setNegativeButton(android.R.string.cancel) { _, _ -> result.cancel() }
                .setOnCancelListener { result.cancel() }
                .show()
            return true
        }

        override fun onJsPrompt(
            view: WebView,
            url: String,
            message: String,
            defaultValue: String,
            result: JsPromptResult,
        ): Boolean {
            val input = EditText(this@MainActivity).apply {
                setText(defaultValue)
                setSelection(text.length)
            }
            AlertDialog.Builder(this@MainActivity)
                .setMessage(message)
                .setView(input)
                .setPositiveButton(android.R.string.ok) { _, _ -> result.confirm(input.text.toString()) }
                .setNegativeButton(android.R.string.cancel) { _, _ -> result.cancel() }
                .setOnCancelListener { result.cancel() }
                .show()
            return true
        }

        // Basic SAF file picker for the import flow that CP5 will use.
        override fun onShowFileChooser(
            webView: WebView,
            filePathCallback: ValueCallback<Array<Uri>>,
            fileChooserParams: WebChromeClient.FileChooserParams,
        ): Boolean {
            fileChooserCallback?.onReceiveValue(null)
            fileChooserCallback = filePathCallback
            return try {
                startActivityForResult(fileChooserParams.createIntent(), FILE_CHOOSER_REQUEST)
                true
            } catch (error: Exception) {
                Log.w(TAG, "No file picker available", error)
                fileChooserCallback = null
                false
            }
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == FILE_CHOOSER_REQUEST) {
            val callback = fileChooserCallback ?: return
            fileChooserCallback = null
            val result = if (resultCode == RESULT_OK) {
                WebChromeClient.FileChooserParams.parseResult(resultCode, data)
            } else {
                null
            }
            callback.onReceiveValue(result)
            return
        }
        super.onActivityResult(requestCode, resultCode, data)
    }

    // ----------------------------------------------------------------- USB glue

    @Suppress("DEPRECATION")
    private fun usbDeviceExtra(intent: Intent): UsbDevice? = try {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent.getParcelableExtra(UsbManager.EXTRA_DEVICE, UsbDevice::class.java)
        } else {
            intent.getParcelableExtra(UsbManager.EXTRA_DEVICE)
        }
    } catch (_: Exception) {
        null
    }

    private fun registerUsbReceiver() {
        if (receiverRegistered) return
        val filter = IntentFilter().apply {
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
            addAction(UsbMonitor.ACTION_USB_PERMISSION)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            // The USB permission result is delivered through this PendingIntent
            // broadcast, so the receiver must be reachable; it only refreshes the
            // read-only USB state and never performs an action from the payload.
            registerReceiver(usbReceiver, filter, Context.RECEIVER_EXPORTED)
        } else {
            @Suppress("DEPRECATION")
            registerReceiver(usbReceiver, filter)
        }
        receiverRegistered = true
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        if (intent?.action == UsbManager.ACTION_USB_DEVICE_ATTACHED && ::usbMonitor.isInitialized) {
            usbMonitor.refresh()
        }
    }

    // -------------------------------------------------------------- lifecycle

    @Deprecated("Deprecated in Java")
    @Suppress("DEPRECATION")
    override fun onBackPressed() {
        val view = webView
        if (view != null && view.canGoBack()) view.goBack() else super.onBackPressed()
    }

    override fun onDestroy() {
        if (receiverRegistered) {
            runCatching { unregisterReceiver(usbReceiver) }
            receiverRegistered = false
        }
        webView?.let { view ->
            runCatching {
                view.stopLoading()
                view.loadUrl("about:blank")
                view.destroy()
            }
        }
        webView = null
        server?.stop()
        server = null
        super.onDestroy()
    }

    private fun showStartupError(error: Exception) {
        val density = resources.displayMetrics.density
        val padding = (24 * density).toInt()
        val message = buildString {
            append("工作台本地服务启动失败。")
            append("\n\n")
            append(error.message ?: error.javaClass.simpleName)
            append("\n\n请重新打开应用；若仍失败，请把该提示反馈给维护者。")
        }
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(padding, padding, padding, padding)
            addView(
                TextView(this@MainActivity).apply {
                    text = message
                    textSize = 16f
                },
            )
        }
        setContentView(layout)
    }

    private companion object {
        const val TAG = "Action5Workbench"
        const val FILE_CHOOSER_REQUEST = 4211
        const val LEGACY_STORAGE_REQUEST = 4105
    }
}
