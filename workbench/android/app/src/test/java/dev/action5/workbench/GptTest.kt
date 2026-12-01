package dev.action5.workbench

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * JVM tests for primary-GPT validation and the hardware-verified boot geometry.
 *
 * Synthetic GPT images are generated in [GptFixtures] with real header/table
 * CRCs, so both the happy path and every corruption rule from
 * `foundation/prep/edl.py` can be checked without a device.
 */
class GptTest {

    @Test
    fun `valid primary gpt exposes names first sector and sector count`() {
        val gpt = GptFixtures.build(
            3,
            listOf(
                TestPartition("boot_a", 100, 512),
                TestPartition("userdata", 1000, 4000),
            ),
        )
        val partitions = Gpt.parse(gpt)
        assertEquals(listOf("boot_a", "userdata"), partitions.keys.toList())
        assertEquals(100L, partitions.getValue("boot_a").first)
        assertEquals(512L, partitions.getValue("boot_a").sectors)
        assertEquals(4000L, partitions.getValue("userdata").sectors)
    }

    @Test
    fun `gpt parser fills an entry table that spans multiple sectors`() {
        // LUN 4 reads 5 sectors; the entry table starts at sector 2 and spans 3.
        val gpt = GptFixtures.build(
            5,
            listOf(
                TestPartition("boot_a", 1000, 512),
                TestPartition("devinfo", 239752, 1),
                TestPartition("abl_a", 66566, 256),
                TestPartition("abl_b", 190279, 256),
                TestPartition("xbl_a", 500, 64),
                TestPartition("xbl_b", 600, 64),
            ),
        )
        assertEquals(6, Gpt.parse(gpt).size)
    }

    @Test
    fun `gpt parser rejects a missing EFI PART magic`() {
        val gpt = GptFixtures.build(3, listOf(TestPartition("boot_a", 0, 1)))
        gpt[TestBytes.SECTOR] = 'X'.code.toByte()
        val error = assertThrows(EdlException::class.java) { Gpt.parse(gpt) }
        assertTrue(error.message!!.contains("EFI PART"))
    }

    @Test
    fun `gpt parser rejects a corrupted header crc`() {
        val gpt = GptFixtures.build(3, listOf(TestPartition("boot_a", 0, 1)))
        gpt[TestBytes.SECTOR + 30] = (gpt[TestBytes.SECTOR + 30].toInt() xor 0x01).toByte()
        val error = assertThrows(EdlException::class.java) { Gpt.parse(gpt) }
        assertTrue(error.message!!.contains("头 CRC"))
    }

    @Test
    fun `gpt parser rejects a corrupted table crc`() {
        val gpt = GptFixtures.build(3, listOf(TestPartition("boot_a", 0, 1)))
        val tableOffset = 2 * TestBytes.SECTOR
        gpt[tableOffset + 60] = (gpt[tableOffset + 60].toInt() xor 0xFF).toByte()
        val error = assertThrows(EdlException::class.java) { Gpt.parse(gpt) }
        assertTrue(error.message!!.contains("分区表 CRC"))
    }

    @Test
    fun `gpt parser rejects a header size outside the sector`() {
        val gpt = GptFixtures.build(3, listOf(TestPartition("boot_a", 0, 1)))
        TestBytes.putU32(gpt, TestBytes.SECTOR + 12, 5000L)
        assertThrows(EdlException::class.java) { Gpt.parse(gpt) }
    }

    @Test
    fun `gpt parser rejects impossible entry dimensions`() {
        val gpt = GptFixtures.build(3, listOf(TestPartition("boot_a", 0, 1)))
        TestBytes.putU32(gpt, TestBytes.SECTOR + 84, 100L) // not a multiple of 8
        GptFixtures.rewriteHeaderCrc(gpt)
        val widthError = assertThrows(EdlException::class.java) { Gpt.parse(gpt) }
        assertTrue(widthError.message!!.contains("维度异常"))

        val second = GptFixtures.build(3, listOf(TestPartition("boot_a", 0, 1)))
        TestBytes.putU32(second, TestBytes.SECTOR + 80, 0L)
        GptFixtures.rewriteHeaderCrc(second)
        val countError = assertThrows(EdlException::class.java) { Gpt.parse(second) }
        assertTrue(countError.message!!.contains("维度异常"))
    }

    @Test
    fun `gpt parser rejects duplicate names and inverted extents`() {
        val duplicate = GptFixtures.build(
            3,
            listOf(TestPartition("same", 0, 1), TestPartition("same", 2, 1)),
        )
        assertThrows(EdlException::class.java) { Gpt.parse(duplicate) }

        val inverted = GptFixtures.build(3, listOf(TestPartition("bad", 10, 2)))
        TestBytes.putU64(inverted, 2 * TestBytes.SECTOR + 32, 20L) // first > last
        GptFixtures.rewriteTableCrc(inverted)
        GptFixtures.rewriteHeaderCrc(inverted)
        val invertedError = assertThrows(EdlException::class.java) { Gpt.parse(inverted) }
        assertTrue(invertedError.message!!.contains("布局异常"))
    }

    @Test
    fun `boot geometry resolves all three partitions from the six luns`() {
        val extents = Gpt.bootGeometry(GptFixtures.buildPrimaryGpts())
        assertEquals(3, extents.size)
        assertEquals(GptExtent(4, 239752, 1), extents.getValue("devinfo"))
        assertEquals(GptExtent(4, 66566, 256), extents.getValue("abl_a"))
        assertEquals(GptExtent(4, 190279, 256), extents.getValue("abl_b"))
    }

    @Test
    fun `boot geometry rejects a missing boot partition`() {
        val gpts = GptFixtures.buildPrimaryGpts().toMutableMap()
        gpts[4] = GptFixtures.build(5, listOf(TestPartition("boot_a", 1000, 512)))
        val error = assertThrows(EdlException::class.java) { Gpt.bootGeometry(gpts) }
        assertTrue(error.message!!.contains("缺少启动分区"))
    }

    @Test
    fun `boot geometry rejects a boot partition on the wrong lun`() {
        val gpts = GptFixtures.buildPrimaryGpts().toMutableMap()
        gpts[0] = GptFixtures.build(
            3,
            listOf(TestPartition("devinfo", 239752, 1)),
        )
        gpts[4] = GptFixtures.build(
            5,
            listOf(TestPartition("abl_a", 66566, 256), TestPartition("abl_b", 190279, 256)),
        )
        val error = assertThrows(EdlException::class.java) { Gpt.bootGeometry(gpts) }
        assertTrue(error.message!!.contains("LUN 4"))
    }

    @Test
    fun `boot geometry rejects a duplicated boot partition across luns`() {
        val gpts = GptFixtures.buildPrimaryGpts().toMutableMap()
        gpts[0] = GptFixtures.build(3, listOf(TestPartition("abl_a", 1, 256)))
        val error = assertThrows(EdlException::class.java) { Gpt.bootGeometry(gpts) }
        assertTrue(error.message!!.contains("重复"))
    }

    @Test
    fun `boot geometry rejects unexpected sector counts`() {
        val gpts = GptFixtures.buildPrimaryGpts().toMutableMap()
        gpts[4] = GptFixtures.build(
            5,
            listOf(
                TestPartition("devinfo", 239752, 2),
                TestPartition("abl_a", 66566, 256),
                TestPartition("abl_b", 190279, 256),
            ),
        )
        val error = assertThrows(EdlException::class.java) { Gpt.bootGeometry(gpts) }
        assertTrue(error.message!!.contains("扇区数异常"))
    }

    @Test
    fun `gpt merge report keeps the first occurrence of duplicate names`() {
        val gpts = GptFixtures.buildPrimaryGpts().toMutableMap()
        gpts[0] = GptFixtures.build(
            3,
            listOf(TestPartition("duplicate", 1, 10), TestPartition("userdata", 100, 400)),
        )
        gpts[1] = GptFixtures.build(3, listOf(TestPartition("duplicate", 2, 20)))
        val merged = Gpt.mergeForReport(gpts)
        assertEquals(GptExtent(0, 1, 10), merged.getValue("duplicate"))
        assertEquals(GptExtent(4, 66566, 256), merged.getValue("abl_a"))
        assertEquals(6, gpts.size)
    }

    @Test
    fun `gpt names decode utf16le`() {
        val gpt = GptFixtures.build(3, listOf(TestPartition("中文分区", 0, 1)))
        assertEquals(listOf("中文分区"), Gpt.parse(gpt).keys.toList())
    }

}
