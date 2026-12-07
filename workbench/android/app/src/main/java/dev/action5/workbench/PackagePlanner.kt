package dev.action5.workbench

/**
 * Pure package planning: dependency rules, rollback shape, storage estimate and
 * the confirmation token.
 *
 * This is the Android port of the semantic subset of
 * `workbench/package_bridge.py` (`Workbench.plan`) and
 * `foundation/host/lifecycle.py` (`check_dependencies`); the camera still
 * re-validates the complete manifest/layout rules in `packages.load_archive` and
 * `CameraDevice.change`, so a plan token can never bypass device-side checks.
 */
object PackagePlanner {
    val KNOWN_PACKAGES = listOf("foundation", "a5CLI", "photo-enhance", "devtools-ui")
    /** Bundled defaults: shipped inside the APK, pinned by build.json SHA-256, not individually signed. */
    val DEFAULT_PACKAGES = listOf("foundation", "a5CLI")
    val OPTIONAL_PACKAGES = setOf("photo-enhance", "devtools-ui")
    val ACTIONS = setOf("install", "uninstall", "rollback")

    private val VERSION_PATTERN =
        Regex("(?:0|[1-9][0-9]{0,5})\\.(?:0|[1-9][0-9]{0,5})\\.(?:0|[1-9][0-9]{0,5})")

    fun versionTuple(version: String): Version {
        if (!VERSION_PATTERN.matches(version)) {
            throw PackageException(400, "invalid_package", "invalid package identity")
        }
        val parts = version.split('.')
        return Version(parts[0].toInt(), parts[1].toInt(), parts[2].toInt())
    }

    /** Port of `lifecycle.check_dependencies`; message text matches the host. */
    fun checkDependencies(packages: Map<String, String>) {
        val foundation = packages["foundation"]?.let(::versionTuple) ?: Version(0, 0, 0)
        for ((capability, minimum) in listOf(
            "a5CLI" to Version(0, 4, 0),
            "photo-enhance" to Version(0, 4, 1),
            "devtools-ui" to Version(0, 4, 2),
        )) {
            val version = packages[capability] ?: continue
            val generation = versionTuple(version)
            val (lower, upper) = when {
                generation >= Version(0, 5, 2) -> Version(0, 5, 2) to Version(0, 6, 0)
                generation >= Version(0, 5, 1) -> Version(0, 5, 1) to Version(0, 6, 0)
                generation >= Version(0, 5, 0) -> Version(0, 5, 0) to Version(0, 6, 0)
                else -> minimum to Version(0, 5, 0)
            }
            if (!(foundation >= lower && foundation < upper)) {
                throw PackageException(
                    400,
                    "dependency_failed",
                    "$capability requires Foundation >=${render(lower)},<${render(upper)}",
                )
            }
        }
        val photo = packages["photo-enhance"]
        if ("devtools-ui" in packages && photo != null && versionTuple(photo) < Version(0, 4, 1)) {
            throw PackageException(
                400,
                "dependency_failed",
                "photo-enhance requires 0.4.1 or newer alongside devtools-ui",
            )
        }
    }

    private fun render(version: Version): String = "${version.major}.${version.minor}.${version.patch}"

    /**
     * Compute the install target exactly like the macOS plan: optionally add
     * Foundation when a capability needs it, upgrade the sub-0.5.0 cohort when
     * Foundation 0.5.x is present, and keep devtools-ui/photo-enhance aligned.
     *
     * @return selected packages (possibly with auto-added entries) and the
     *         proposed installed version map.
     */
    fun installTarget(
        installed: Map<String, String>,
        selected: List<String>,
        available: Map<String, String>,
    ): Pair<List<String>, Map<String, String>> {
        if (selected.isEmpty() || selected.size != selected.toSet().size ||
            selected.any { it !in KNOWN_PACKAGES }
        ) {
            throw PackageException(400, "invalid_selection", "请至少选择一个已知的能力包。")
        }
        val chosen = ArrayList(selected)
        val proposed = LinkedHashMap(installed)
        for (id in selected) {
            val version = available[id]
                ?: throw PackageException(400, "not_imported", "请先导入所选能力包：$id")
            proposed[id] = version
        }
        val foundation = proposed["foundation"]?.let(::versionTuple) ?: Version(0, 0, 0)
        val capabilityVersions = chosen.filter { it != "foundation" }.map {
            versionTuple(proposed.getValue(it))
        }
        val minimum = when {
            capabilityVersions.any { it >= Version(0, 5, 2) } -> Version(0, 5, 2)
            capabilityVersions.any { it >= Version(0, 5, 1) } -> Version(0, 5, 1)
            capabilityVersions.any { it >= Version(0, 5, 0) } -> Version(0, 5, 0)
            "devtools-ui" in proposed -> Version(0, 4, 2)
            "photo-enhance" in proposed -> Version(0, 4, 1)
            else -> Version(0, 4, 0)
        }
        if (foundation < minimum) {
            if ("foundation" !in chosen) chosen.add(0, "foundation")
            proposed["foundation"] = available["foundation"]
                ?: throw PackageException(400, "not_imported", "缺少 Foundation 能力包，无法满足依赖。")
        }
        val foundationVersion = versionTuple(proposed.getValue("foundation"))
        if (foundationVersion >= Version(0, 5, 0) && foundationVersion < Version(0, 6, 0)) {
            for (key in proposed.keys.toList()) {
                if (key == "foundation" || versionTuple(proposed.getValue(key)) >= Version(0, 5, 0)) continue
                val version = available[key]
                    ?: throw PackageException(
                        400,
                        "not_imported",
                        "Import $key 0.5.0 or newer before upgrading Foundation",
                    )
                if (versionTuple(version) < Version(0, 5, 0)) {
                    throw PackageException(
                        400,
                        "not_imported",
                        "Import $key 0.5.0 or newer before upgrading Foundation",
                    )
                }
                if (key !in chosen) chosen.add(key)
                proposed[key] = version
            }
        }
        if ("devtools-ui" in proposed && "photo-enhance" in proposed &&
            versionTuple(proposed.getValue("photo-enhance")) < Version(0, 4, 1)
        ) {
            val version = available["photo-enhance"]
                ?: throw PackageException(
                    400,
                    "not_imported",
                    "Import photo-enhance 0.4.1 or newer before adding devtools-ui to this camera",
                )
            if (versionTuple(version) < Version(0, 4, 1)) {
                throw PackageException(
                    400,
                    "not_imported",
                    "Import photo-enhance 0.4.1 or newer before adding devtools-ui to this camera",
                )
            }
            if ("photo-enhance" !in chosen) chosen.add("photo-enhance")
            proposed["photo-enhance"] = version
        }
        checkDependencies(proposed)
        return chosen to proposed
    }

    fun uninstallTarget(installed: Map<String, String>, selected: List<String>): Map<String, String> {
        if (selected.isEmpty() || selected.size != selected.toSet().size ||
            selected.any { it !in KNOWN_PACKAGES }
        ) {
            throw PackageException(400, "invalid_selection", "请至少选择一个已知的能力包。")
        }
        val proposed = LinkedHashMap(installed)
        for (id in selected) {
            if (id !in proposed) {
                throw PackageException(400, "not_installed", "所选能力包尚未安装：$id")
            }
            proposed.remove(id)
        }
        if ("foundation" in selected && proposed.isNotEmpty()) {
            throw PackageException(
                400,
                "dependency_failed",
                "请先卸载仍依赖 Foundation 的能力包，或把它们纳入同一次卸载。",
            )
        }
        checkDependencies(proposed)
        return proposed
    }

    /**
     * Coarse fail-closed `/data` capacity gate before staging.
     *
     * The macOS bridge uses the exact `storage_gate.estimate_transaction`; here
     * the same intent is enforced with a conservative estimate: two copies of
     * every staged byte (stage + transaction journal snapshots) plus 1 MiB and
     * a file-count reserve.
     */
    fun estimateStorage(
        state: DeviceState,
        stagedBytes: Long,
        stagedFiles: Int,
    ): StorageEstimate {
        val requiredBytes = stagedBytes * 2 + 1024 * 1024
        val requiredInodes = stagedFiles.toLong() + 64
        val ok = !state.pending && state.dataFreeBytes >= requiredBytes &&
            state.dataFreeInodes >= requiredInodes
        return StorageEstimate(
            ok = ok,
            freeBytes = state.dataFreeBytes,
            requiredBytes = requiredBytes,
            freeInodes = state.dataFreeInodes,
            requiredInodes = requiredInodes,
            pending = state.pending,
        )
    }

    /** Same canonical JSON as `packages.json_bytes` (`sort_keys`, compact, "\n"). */
    fun canonicalJson(value: JsonValue): String {
        val out = StringBuilder()
        writeCanonical(value, out)
        return out.toString()
    }

    private fun writeCanonical(value: JsonValue, out: StringBuilder) {
        when (value) {
            is JsonValue.Null -> out.append("null")
            is JsonValue.Bool -> out.append(if (value.value) "true" else "false")
            is JsonValue.Num -> out.append(value.value)
            is JsonValue.Str -> writeString(value.value, out)
            is JsonValue.Arr -> {
                out.append('[')
                value.values.forEachIndexed { index, element ->
                    if (index > 0) out.append(',')
                    writeCanonical(element, out)
                }
                out.append(']')
            }
            is JsonValue.Obj -> {
                out.append('{')
                var first = true
                for (key in value.values.keys.sorted()) {
                    if (!first) out.append(',')
                    first = false
                    writeString(key, out)
                    out.append(':')
                    writeCanonical(value.values.getValue(key), out)
                }
                out.append('}')
            }
        }
    }

    private fun writeString(text: String, out: StringBuilder) {
        out.append('"')
        for (character in text) {
            when (character) {
                '"' -> out.append("\\\"")
                '\\' -> out.append("\\\\")
                '\n' -> out.append("\\n")
                '\r' -> out.append("\\r")
                '\t' -> out.append("\\t")
                else -> if (character < ' ') {
                    out.append("\\u").append(character.code.toString(16).padStart(4, '0'))
                } else {
                    out.append(character)
                }
            }
        }
        out.append('"')
    }

    /**
     * Plan confirmation token: SHA-256 over the canonical plan details, the same
     * idea as `package_bridge.Workbench.plan` (`sha256(json_bytes(token_details))`).
     * Storage estimates are excluded so a changed free-space reading does not
     * invalidate a plan the operator is reviewing.
     */
    fun token(
        action: String,
        packages: List<String>,
        before: Map<String, String>,
        after: Map<String, String>,
        fingerprints: Map<String, String>,
        history: Map<String, String>?,
    ): String {
        val details = linkedMapOf<String, Any?>(
            "action" to action,
            "packages" to packages,
            "before" to before,
            "after" to after,
            "fingerprints" to fingerprints,
        )
        if (history != null) details["history"] = history
        return Digests.sha256Hex((canonicalJson(json(details)) + "\n").toByteArray(Charsets.UTF_8))
    }
}

data class StorageEstimate(
    val ok: Boolean,
    val freeBytes: Long,
    val requiredBytes: Long,
    val freeInodes: Long,
    val requiredInodes: Long,
    val pending: Boolean,
) {
    fun toJson(): JsonValue = jsonObject(
        linkedMapOf(
            "ok" to ok,
            "free_bytes" to freeBytes,
            "required_bytes" to requiredBytes,
            "free_inodes" to freeInodes,
            "required_inodes" to requiredInodes,
            "pending" to pending,
        ),
    )
}

/** One fully computed package plan (the `/api/plan` response body). */
data class PackagePlan(
    val action: String,
    val packages: List<String>,
    val before: Map<String, String>,
    val after: Map<String, String>,
    val fingerprints: Map<String, String>,
    val history: Map<String, String>?,
    val storage: StorageEstimate,
    val token: String,
) {
    fun toJson(): JsonValue = jsonObject(
        linkedMapOf(
            "ok" to true,
            "domain" to "legacy",
            "action" to action,
            "packages" to packages,
            "before" to before,
            "after" to after,
            "fingerprints" to fingerprints,
            "history" to history,
            "storage" to storage.toJson(),
            "token" to token,
        ),
    )
}


/** Three-component capability version; [compareTo] orders numerically. */
data class Version(val major: Int, val minor: Int, val patch: Int) : Comparable<Version> {
    override fun compareTo(other: Version): Int {
        if (major != other.major) return major.compareTo(other.major)
        if (minor != other.minor) return minor.compareTo(other.minor)
        return patch.compareTo(other.patch)
    }

    override fun toString(): String = "$major.$minor.$patch"
}
