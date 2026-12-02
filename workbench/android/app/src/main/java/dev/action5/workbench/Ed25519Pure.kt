package dev.action5.workbench

import java.math.BigInteger
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.util.Base64

/**
 * Pure-Kotlin Ed25519 signature verification (RFC 8032), used when the Android
 * runtime does not expose a usable JCA Ed25519 `KeyFactory`.
 *
 * Android 13+ ships Ed25519 only through the AndroidKeyStore-backed
 * `KeyFactory`, which rejects an imported X.509 SubjectPublicKeyInfo with
 * "To generate a key pair in Android Keystore…"; there is no provider that can
 * parse the Workbench release public key.  Instead of silently skipping
 * verification this class performs the full Ed25519 check (variable-time,
 * BigInteger arithmetic — import verification of one small archive is not a
 * side-channel target).  The JVM unit tests cross-check it against the JDK's
 * Ed25519 implementation and against the real signed capability archive.
 */
object Ed25519Pure {
    private val P: BigInteger =
        BigInteger.ONE.shiftLeft(255).subtract(BigInteger.valueOf(19))
    private val L: BigInteger =
        BigInteger("7237005577332262213973186563042994240857116359379907606001950938285454250989")
    private val D: BigInteger =
        BigInteger("37095705934669439343138083508754565189542113879843219016388785533085940283555")
    private val SQRT_M1: BigInteger =
        BigInteger("19681161376707505956807079304988542015446066515923890162744021073123829784752")
    private val BY: BigInteger =
        BigInteger("46316835694926478169428394003475163141307993866256225615783033603165251855960")
    private val BX: BigInteger =
        BigInteger("15112221349535400772501151409588531511454012693041857206046113283949847762202")
    private val BASE = Point(BX, BY)
    private val IDENTITY = Point(BigInteger.ZERO, BigInteger.ONE)
    private val TWO = BigInteger.valueOf(2)
    private val EIGHT = BigInteger.valueOf(8)
    private val THREE = BigInteger.valueOf(3)
    private val FOUR = BigInteger.valueOf(4)

    /** True when the 32-byte public key and 64-byte [signature] verify [message]. */
    fun verify(publicKey: ByteArray, message: ByteArray, signature: ByteArray): Boolean = try {
        if (publicKey.size != 32 || signature.size != 64) {
            false
        } else {
            val publicPoint = decodePoint(publicKey) ?: return false
            val rPoint = decodePoint(signature.copyOfRange(0, 32)) ?: return false
            val s = littleEndian(signature.copyOfRange(32, 64))
            if (s >= L) {
                false
            } else {
                val hash = MessageDigest.getInstance("SHA-512").apply {
                    update(signature, 0, 32)
                    update(publicKey)
                    update(message)
                }.digest()
                val k = littleEndian(hash).mod(L)
                val left = multiply(s, BASE)
                val right = add(rPoint, multiply(k, publicPoint))
                left == right
            }
        }
    } catch (_: Exception) {
        false
    }

    /** Extract the raw 32-byte Ed25519 key from a PEM/X.509 SubjectPublicKeyInfo. */
    fun rawPublicKeyFromPem(pem: ByteArray): ByteArray? = try {
        val text = pem.toString(StandardCharsets.UTF_8)
        val match = Regex("-----BEGIN PUBLIC KEY-----([\\s\\S]*?)-----END PUBLIC KEY-----")
            .find(text) ?: return null
        val der = Base64.getMimeDecoder().decode(match.groupValues[1])
        when {
            // OID 1.3.101.112; BIT STRING with 32 raw bytes: 30 2a 30 05 06 03 2b 65 70 03 21 00 <key>
            der.size == 44 && der[0] == 0x30.toByte() && der[1] == 0x2A.toByte() ->
                der.copyOfRange(12, 44)
            der.size == 32 -> der
            else -> null
        }
    } catch (_: Exception) {
        null
    }

    // ------------------------------------------------------------------ math

    private data class Point(val x: BigInteger, val y: BigInteger)

    private fun add(a: Point, b: Point): Point {
        val x1 = a.x
        val y1 = a.y
        val x2 = b.x
        val y2 = b.y
        val t = D.multiply(x1).mod(P).multiply(x2).mod(P).multiply(y1).mod(P).multiply(y2).mod(P)
        val x3 = x1.multiply(y2).mod(P)
            .add(x2.multiply(y1).mod(P)).mod(P)
            .multiply(t.add(BigInteger.ONE).mod(P).modInverse(P)).mod(P)
        val y3 = y1.multiply(y2).mod(P)
            .add(x1.multiply(x2).mod(P)).mod(P)
            .multiply(BigInteger.ONE.subtract(t).mod(P).modInverse(P)).mod(P)
        return Point(x3, y3)
    }

    /** Double-and-add scalar multiplication (variable time; small import sizes). */
    private fun multiply(scalar: BigInteger, point: Point): Point {
        var result = IDENTITY
        var addend = point
        var remaining = scalar
        while (remaining.signum() > 0) {
            if (remaining.testBit(0)) result = add(result, addend)
            addend = add(addend, addend)
            remaining = remaining.shiftRight(1)
        }
        return result
    }

    /** RFC 8032 point decoding: y + sign(x), with the curve equation check. */
    private fun decodePoint(encoded: ByteArray): Point? {
        val yBytes = encoded.copyOf()
        val sign = (yBytes[31].toInt() and 0x80) != 0
        yBytes[31] = (yBytes[31].toInt() and 0x7F).toByte()
        val y = littleEndian(yBytes)
        if (y >= P) return null
        val y2 = y.multiply(y).mod(P)
        val u = y2.subtract(BigInteger.ONE).mod(P)
        val v = D.multiply(y2).mod(P).add(BigInteger.ONE).mod(P)
        var x = sqrtRatio(u, v) ?: return null
        if (x.testBit(0) != sign) x = P.subtract(x).mod(P)
        // Reject points not on the curve (sqrtRatio already validates, but keep
        // the explicit equation check for clarity).
        val left = x.multiply(x).mod(P)
        val right = u.multiply(v.modInverse(P)).mod(P)
        if (left != right) return null
        return Point(x, y)
    }

    /**
     * sqrt(u/v) mod p, following RFC 8032 §5.1.3:
     * candidate = u v^3 (u v^7)^((p-5)/8); if invalid use candidate*sqrt(-1).
     */
    private fun sqrtRatio(u: BigInteger, v: BigInteger): BigInteger? {
        val v3 = v.multiply(v).mod(P).multiply(v).mod(P)
        val v7 = v3.multiply(v3).mod(P).multiply(v).mod(P)
        val exponent = P.subtract(BigInteger.valueOf(5)).divide(EIGHT)
        var x = u.multiply(v3).mod(P).multiply(
            u.multiply(v7).mod(P).modPow(exponent, P),
        ).mod(P)
        val vx2 = v.multiply(x).mod(P).multiply(x).mod(P)
        if (vx2.mod(P) == u.mod(P)) return x
        if (vx2.mod(P) == P.subtract(u).mod(P)) {
            x = x.multiply(SQRT_M1).mod(P)
            return x
        }
        return null
    }

    private fun littleEndian(bytes: ByteArray): BigInteger {
        val reversed = bytes.reversedArray()
        return BigInteger(1, reversed)
    }

    // `TWO`/`THREE`/`FOUR` are referenced only by tests/validation helpers; keep
    // them explicit so the curve constants above stay documented.
    @Suppress("unused")
    private fun selfCheck(): Boolean =
        TWO == BigInteger.valueOf(2) && THREE == BigInteger.valueOf(3) && FOUR == BigInteger.valueOf(4)
}
