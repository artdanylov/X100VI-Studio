using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using PortableDeviceApiLib;
using PortableDeviceTypesLib;
using _tagpropertykey = PortableDeviceApiLib._tagpropertykey;
using IPortableDeviceValues = PortableDeviceApiLib.IPortableDeviceValues;
using IPortableDevicePropVariantCollection = PortableDeviceApiLib.IPortableDevicePropVariantCollection;
using tag_inner_PROPVARIANT = PortableDeviceApiLib.tag_inner_PROPVARIANT;

// Fujifilm X100VI USB RAW Conversion & Settings Backup/Restore over Windows WPD/MTP.
// Works with Windows 11's inbox WPD driver (no Zadig / WinUSB driver replacement needed).
// Protocol ported from petabyt/libfuji (lib/fuji_usb.c).
class FujiUsbMtp {
    [ComImport, Guid("a1567595-4c2f-4574-a6fa-ecef917b9a40"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPortableDeviceManagerRaw {
        void GetDevices([In, Out, MarshalAs(UnmanagedType.LPArray, ArraySubType = UnmanagedType.LPWStr)] string[] pPnPDeviceIDs, ref uint pcPnPDeviceIDs);
        void RefreshDeviceList();
        void GetDeviceFriendlyName([MarshalAs(UnmanagedType.LPWStr)] string pszPnPDeviceID, [Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pDeviceFriendlyName, ref uint pcchDeviceFriendlyName);
        void GetDeviceDescription([MarshalAs(UnmanagedType.LPWStr)] string pszPnPDeviceID, [Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pDeviceDescription, ref uint pcchDeviceDescription);
        void GetDeviceManufacturer([MarshalAs(UnmanagedType.LPWStr)] string pszPnPDeviceID, [Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pDeviceManufacturer, ref uint pcchDeviceManufacturer);
    }
    static readonly Guid WPD_COMMON_GUID = new Guid("F0422A9C-5DC8-4440-B5BD-5DF28835658A");
    static readonly Guid WPD_MTP_EXT_GUID = new Guid("4D545058-1A2E-4106-A357-771E0819FC56");
    static readonly Guid WPD_CLIENT_GUID = new Guid("204D9F0C-2292-4080-9F42-40664E70F859");

    static _tagpropertykey Key(Guid g, uint pid) {
        var k = new _tagpropertykey();
        k.fmtid = g;
        k.pid = pid;
        return k;
    }

    static readonly _tagpropertykey WPD_PROPERTY_COMMON_COMMAND_CATEGORY = Key(WPD_COMMON_GUID, 1001);
    static readonly _tagpropertykey WPD_PROPERTY_COMMON_COMMAND_ID = Key(WPD_COMMON_GUID, 1002);
    static readonly _tagpropertykey WPD_PROPERTY_COMMON_HRESULT = Key(WPD_COMMON_GUID, 1003);

    static readonly _tagpropertykey WPD_CLIENT_NAME = Key(WPD_CLIENT_GUID, 2);
    static readonly _tagpropertykey WPD_CLIENT_MAJOR_VERSION = Key(WPD_CLIENT_GUID, 3);
    static readonly _tagpropertykey WPD_CLIENT_MINOR_VERSION = Key(WPD_CLIENT_GUID, 4);
    static readonly _tagpropertykey WPD_CLIENT_REVISION = Key(WPD_CLIENT_GUID, 5);

    const uint CMD_NO_DATA = 12;
    const uint CMD_READ = 13;
    const uint CMD_WRITE = 14;
    const uint CMD_READ_DATA = 15;
    const uint CMD_WRITE_DATA = 16;
    const uint CMD_END_TRANSFER = 17;

    static readonly _tagpropertykey PROP_OP_CODE = Key(WPD_MTP_EXT_GUID, 1001);
    static readonly _tagpropertykey PROP_OP_PARAMS = Key(WPD_MTP_EXT_GUID, 1002);
    static readonly _tagpropertykey PROP_RESP_CODE = Key(WPD_MTP_EXT_GUID, 1003);
    static readonly _tagpropertykey PROP_TX_CONTEXT = Key(WPD_MTP_EXT_GUID, 1006);
    static readonly _tagpropertykey PROP_TX_TOTAL_SIZE = Key(WPD_MTP_EXT_GUID, 1007);
    static readonly _tagpropertykey PROP_TX_BYTES_TO_READ = Key(WPD_MTP_EXT_GUID, 1008);
    static readonly _tagpropertykey PROP_TX_BYTES_READ = Key(WPD_MTP_EXT_GUID, 1009);
    static readonly _tagpropertykey PROP_TX_BYTES_TO_WRITE = Key(WPD_MTP_EXT_GUID, 1010);
    static readonly _tagpropertykey PROP_TX_BYTES_WRITTEN = Key(WPD_MTP_EXT_GUID, 1011);
    static readonly _tagpropertykey PROP_TX_DATA = Key(WPD_MTP_EXT_GUID, 1012);
    static readonly _tagpropertykey PROP_OPTIMAL_BUF = Key(WPD_MTP_EXT_GUID, 1013);

    static IPortableDeviceValues NewValues() {
        return (IPortableDeviceValues)new PortableDeviceValuesClass();
    }

    static IPortableDevicePropVariantCollection MakeParams(params uint[] values) {
        var col = (IPortableDevicePropVariantCollection)new PortableDevicePropVariantCollectionClass();
        foreach (uint v in values) {
            IntPtr mem = Marshal.AllocCoTaskMem(24);
            try {
                for (int i = 0; i < 24; i++) Marshal.WriteByte(mem, i, 0);
                Marshal.WriteInt16(mem, 0, 19); // VT_UI4
                Marshal.WriteInt32(mem, 8, unchecked((int)v));
                var pv = (tag_inner_PROPVARIANT)Marshal.PtrToStructure(mem, typeof(tag_inner_PROPVARIANT));
                col.Add(ref pv);
            } finally {
                Marshal.FreeCoTaskMem(mem);
            }
        }
        return col;
    }

    static void CheckHr(IPortableDeviceValues res, string op) {
        var kHr = WPD_PROPERTY_COMMON_HRESULT;
        int hr;
        try {
            res.GetErrorValue(ref kHr, out hr);
            if (hr < 0) throw new Exception(op + " HRESULT=0x" + hr.ToString("X8"));
        } catch (COMException) { }
    }

    static uint MtpNoData(IPortableDevice dev, uint opcode, params uint[] p) {
        var cmd = NewValues();
        var kCat = WPD_PROPERTY_COMMON_COMMAND_CATEGORY;
        var kId = WPD_PROPERTY_COMMON_COMMAND_ID;
        var kOp = PROP_OP_CODE;
        var kParams = PROP_OP_PARAMS;
        var g = WPD_MTP_EXT_GUID;
        cmd.SetGuidValue(ref kCat, ref g);
        cmd.SetUnsignedIntegerValue(ref kId, CMD_NO_DATA);
        cmd.SetUnsignedIntegerValue(ref kOp, opcode);
        cmd.SetIPortableDevicePropVariantCollectionValue(ref kParams, MakeParams(p));
        IPortableDeviceValues res;
        dev.SendCommand(0, cmd, out res);
        CheckHr(res, "MTP 0x" + opcode.ToString("X4"));
        var kRc = PROP_RESP_CODE;
        uint rc;
        res.GetUnsignedIntegerValue(ref kRc, out rc);
        return rc;
    }

    static byte[] MtpRead(IPortableDevice dev, uint opcode, out uint rc, params uint[] p) {
        var cmd = NewValues();
        var kCat = WPD_PROPERTY_COMMON_COMMAND_CATEGORY;
        var kId = WPD_PROPERTY_COMMON_COMMAND_ID;
        var kOp = PROP_OP_CODE;
        var kParams = PROP_OP_PARAMS;
        var g = WPD_MTP_EXT_GUID;
        cmd.SetGuidValue(ref kCat, ref g);
        cmd.SetUnsignedIntegerValue(ref kId, CMD_READ);
        cmd.SetUnsignedIntegerValue(ref kOp, opcode);
        cmd.SetIPortableDevicePropVariantCollectionValue(ref kParams, MakeParams(p));
        IPortableDeviceValues res;
        dev.SendCommand(0, cmd, out res);
        CheckHr(res, "MTP Read 0x" + opcode.ToString("X4"));

        var kCtx = PROP_TX_CONTEXT;
        var kTot = PROP_TX_TOTAL_SIZE;
        var kOpt = PROP_OPTIMAL_BUF;
        string ctx;
        ulong totalSize;
        uint optBuf = 262144;
        res.GetStringValue(ref kCtx, out ctx);
        res.GetUnsignedLargeIntegerValue(ref kTot, out totalSize);
        try { res.GetUnsignedIntegerValue(ref kOpt, out optBuf); } catch { }
        if (optBuf == 0 || optBuf > 1024 * 1024) optBuf = 262144;

        using (var ms = new MemoryStream()) {
            ulong readSoFar = 0;
            bool unknownLen = (totalSize == 0xFFFFFFFFUL || totalSize == 0xFFFFFFFFFFFFFFFFUL);
            while (unknownLen || readSoFar < totalSize) {
                uint toRead = unknownLen ? optBuf : (uint)Math.Min((ulong)optBuf, totalSize - readSoFar);
                if (toRead == 0) break;
                var rCmd = NewValues();
                rCmd.SetGuidValue(ref kCat, ref g);
                rCmd.SetUnsignedIntegerValue(ref kId, CMD_READ_DATA);
                rCmd.SetStringValue(ref kCtx, ctx);
                var kToRead = PROP_TX_BYTES_TO_READ;
                rCmd.SetUnsignedIntegerValue(ref kToRead, toRead);
                byte[] scratch = new byte[toRead];
                var kData = PROP_TX_DATA;
                rCmd.SetBufferValue(ref kData, ref scratch[0], toRead);

                IPortableDeviceValues rRes;
                dev.SendCommand(0, rCmd, out rRes);
                CheckHr(rRes, "MTP ReadData");

                var kRead = PROP_TX_BYTES_READ;
                uint actualRead = 0;
                rRes.GetUnsignedIntegerValue(ref kRead, out actualRead);
                if (actualRead == 0) break;

                IntPtr ptrHolder = Marshal.AllocHGlobal(IntPtr.Size);
                IntPtr bufPtr = IntPtr.Zero;
                uint bufLen = 0;
                try {
                    Marshal.WriteIntPtr(ptrHolder, IntPtr.Zero);
                    rRes.GetBufferValue(ref kData, ptrHolder, out bufLen);
                    bufPtr = Marshal.ReadIntPtr(ptrHolder);
                    int n = (int)Math.Min(actualRead, bufLen);
                    byte[] chunk = new byte[n];
                    Marshal.Copy(bufPtr, chunk, 0, n);
                    ms.Write(chunk, 0, n);
                    readSoFar += (ulong)n;
                } finally {
                    if (bufPtr != IntPtr.Zero) Marshal.FreeCoTaskMem(bufPtr);
                    Marshal.FreeHGlobal(ptrHolder);
                }
                if (unknownLen && actualRead < toRead) break;
            }

            var eCmd = NewValues();
            eCmd.SetGuidValue(ref kCat, ref g);
            eCmd.SetUnsignedIntegerValue(ref kId, CMD_END_TRANSFER);
            eCmd.SetStringValue(ref kCtx, ctx);
            IPortableDeviceValues eRes;
            dev.SendCommand(0, eCmd, out eRes);
            CheckHr(eRes, "MTP EndRead");
            var kRc = PROP_RESP_CODE;
            eRes.GetUnsignedIntegerValue(ref kRc, out rc);
            return ms.ToArray();
        }
    }

    static uint MtpWrite(IPortableDevice dev, uint opcode, byte[] data, params uint[] p) {
        var cmd = NewValues();
        var kCat = WPD_PROPERTY_COMMON_COMMAND_CATEGORY;
        var kId = WPD_PROPERTY_COMMON_COMMAND_ID;
        var kOp = PROP_OP_CODE;
        var kParams = PROP_OP_PARAMS;
        var kTot = PROP_TX_TOTAL_SIZE;
        var g = WPD_MTP_EXT_GUID;
        cmd.SetGuidValue(ref kCat, ref g);
        cmd.SetUnsignedIntegerValue(ref kId, CMD_WRITE);
        cmd.SetUnsignedIntegerValue(ref kOp, opcode);
        cmd.SetIPortableDevicePropVariantCollectionValue(ref kParams, MakeParams(p));
        cmd.SetUnsignedLargeIntegerValue(ref kTot, (ulong)data.Length);
        IPortableDeviceValues res;
        dev.SendCommand(0, cmd, out res);
        CheckHr(res, "MTP Write 0x" + opcode.ToString("X4"));

        var kCtx = PROP_TX_CONTEXT;
        var kOpt = PROP_OPTIMAL_BUF;
        string ctx;
        uint optBuf = 261632;
        res.GetStringValue(ref kCtx, out ctx);
        try { res.GetUnsignedIntegerValue(ref kOpt, out optBuf); } catch { }
        if (optBuf == 0 || optBuf > 261632) optBuf = 261632;

        int offset = 0;
        while (offset < data.Length) {
            int n = Math.Min((int)optBuf, data.Length - offset);
            byte[] chunk = new byte[n];
            Buffer.BlockCopy(data, offset, chunk, 0, n);

            var wCmd = NewValues();
            wCmd.SetGuidValue(ref kCat, ref g);
            wCmd.SetUnsignedIntegerValue(ref kId, CMD_WRITE_DATA);
            wCmd.SetStringValue(ref kCtx, ctx);
            var kToWrite = PROP_TX_BYTES_TO_WRITE;
            wCmd.SetUnsignedIntegerValue(ref kToWrite, (uint)n);
            var kData = PROP_TX_DATA;
            wCmd.SetBufferValue(ref kData, ref chunk[0], (uint)n);

            IPortableDeviceValues wRes;
            dev.SendCommand(0, wCmd, out wRes);
            CheckHr(wRes, "MTP WriteData");
            var kWritten = PROP_TX_BYTES_WRITTEN;
            uint written = 0;
            wRes.GetUnsignedIntegerValue(ref kWritten, out written);
            offset += (written > 0) ? (int)written : n;
        }

        var eCmd = NewValues();
        eCmd.SetGuidValue(ref kCat, ref g);
        eCmd.SetUnsignedIntegerValue(ref kId, CMD_END_TRANSFER);
        eCmd.SetStringValue(ref kCtx, ctx);
        IPortableDeviceValues eRes;
        dev.SendCommand(0, eCmd, out eRes);
        CheckHr(eRes, "MTP EndWrite");
        var kRc = PROP_RESP_CODE;
        uint rc;
        eRes.GetUnsignedIntegerValue(ref kRc, out rc);
        return rc;
    }

    static IPortableDevice OpenFujiCamera(out string friendlyName, out string deviceId) {
        var mgr = (IPortableDeviceManagerRaw)new PortableDeviceManagerClass();
        uint count = 0;
        mgr.GetDevices(null, ref count);
        if (count == 0) throw new Exception("No WPD/USB cameras found. Connect X100VI over USB in 'USB RAW CONV./BACKUP RESTORE' mode.");
        string[] ids = new string[count];
        mgr.GetDevices(ids, ref count);

        string chosenId = null;
        string chosenName = "";
        foreach (string id in ids) {
            uint nameLen = 0;
            mgr.GetDeviceFriendlyName(id, null, ref nameLen);
            var sb = new StringBuilder((int)nameLen);
            if (nameLen > 0) mgr.GetDeviceFriendlyName(id, sb, ref nameLen);
            string fn = sb.ToString();
            uint mfrLen = 0;
            mgr.GetDeviceManufacturer(id, null, ref mfrLen);
            var msb = new StringBuilder((int)mfrLen);
            if (mfrLen > 0) mgr.GetDeviceManufacturer(id, msb, ref mfrLen);
            string mfr = msb.ToString();
            if (id.IndexOf("vid_04cb", StringComparison.OrdinalIgnoreCase) >= 0 ||
                mfr.IndexOf("FUJI", StringComparison.OrdinalIgnoreCase) >= 0 ||
                fn.IndexOf("X100", StringComparison.OrdinalIgnoreCase) >= 0) {
                chosenId = id;
                chosenName = fn;
                break;
            }
        }
        if (chosenId == null) throw new Exception("Fujifilm camera (VID_04CB) not found among " + count + " WPD device(s).");

        var clientInfo = NewValues();
        var kName = WPD_CLIENT_NAME;
        var kMaj = WPD_CLIENT_MAJOR_VERSION;
        var kMin = WPD_CLIENT_MINOR_VERSION;
        var kRev = WPD_CLIENT_REVISION;
        clientInfo.SetStringValue(ref kName, "X100VI-Remote");
        clientInfo.SetUnsignedIntegerValue(ref kMaj, 1);
        clientInfo.SetUnsignedIntegerValue(ref kMin, 0);
        clientInfo.SetUnsignedIntegerValue(ref kRev, 0);

        var dev = (IPortableDevice)new PortableDeviceClass();
        dev.Open(chosenId, clientInfo);
        friendlyName = chosenName;
        deviceId = chosenId;
        return dev;
    }

    static ushort GetUsbMode(IPortableDevice dev) {
        uint rc;
        byte[] d = MtpRead(dev, 0x1015, out rc, 0xD16E);
        if (rc != 0x2001 || d.Length < 2) return 0;
        return BitConverter.ToUInt16(d, 0);
    }

    static byte[] BuildRawObjectInfo(uint rafSize) {
        string fname = "FUP_FILE.dat";
        using (var ms = new MemoryStream()) {
            byte[] hdr = new byte[52];
            BitConverter.GetBytes((uint)0).CopyTo(hdr, 0);       // storage_id
            BitConverter.GetBytes((ushort)0xF802).CopyTo(hdr, 4);// obj_format = FUJI RAW
            BitConverter.GetBytes((ushort)0).CopyTo(hdr, 6);     // protection
            BitConverter.GetBytes(rafSize).CopyTo(hdr, 8);       // compressed_size
            ms.Write(hdr, 0, hdr.Length);
            ms.WriteByte((byte)(fname.Length + 1));
            byte[] u16 = Encoding.Unicode.GetBytes(fname + "\0");
            ms.Write(u16, 0, u16.Length);
            ms.WriteByte(0); // date_created
            ms.WriteByte(0); // date_modified
            ms.WriteByte(0); // keywords
            return ms.ToArray();
        }
    }

    static int Main(string[] args) {
        if (args.Length == 0) {
            Console.WriteLine("Usage:");
            Console.WriteLine("  FujiUsbMtp.exe info");
            Console.WriteLine("  FujiUsbMtp.exe backup <out.dat>");
            Console.WriteLine("  FujiUsbMtp.exe restore <in.dat>");
            Console.WriteLine("  FujiUsbMtp.exe rawconv <in.raf> <out.jpg> [--d185 <bin>] [--dump-d185 <out.bin>] [--preview]");
            return 1;
        }
        try {
            string name, id;
            var dev = OpenFujiCamera(out name, out id);
            try {
                ushort mode = GetUsbMode(dev);
                string modeName = mode == 6 ? "USB RAW CONV / BACKUP RESTORE" : (mode == 5 ? "USB TETHER" : (mode == 8 ? "USB WEBCAM" : "Mode " + mode));
                Console.WriteLine("USB Camera: " + name + " | USBMode(0xD16E)=" + mode + " (" + modeName + ")");

                string cmd = args[0].ToLowerInvariant();
                if (cmd == "info") {
                    return 0;
                }
                if (mode != 6) {
                    Console.WriteLine("ERROR: Camera must be in 'USB RAW CONV./BACKUP RESTORE' mode (0xD16E=6, got " + mode + ").");
                    return 2;
                }
                if (cmd == "backup" && args.Length >= 2) {
                    uint rc;
                    MtpRead(dev, 0x1008, out rc, 0);
                    byte[] data = MtpRead(dev, 0x1009, out rc, 0);
                    if (rc != 0x2001) throw new Exception("GetObject(0) returned 0x" + rc.ToString("X4"));
                    File.WriteAllBytes(args[1], data);
                    Console.WriteLine("BACKUP_OK " + args[1] + " (" + data.Length + " bytes)");
                    return 0;
                }
                if (cmd == "restore" && args.Length >= 2) {
                    byte[] data = File.ReadAllBytes(args[1]);
                    byte[] oi = new byte[1088];
                    BitConverter.GetBytes((uint)0).CopyTo(oi, 0);
                    BitConverter.GetBytes((ushort)0x5000).CopyTo(oi, 4);
                    BitConverter.GetBytes((ushort)0).CopyTo(oi, 6);
                    BitConverter.GetBytes((uint)data.Length).CopyTo(oi, 8);
                    uint rc1 = MtpWrite(dev, 0x100C, oi, 0, 0);
                    if (rc1 != 0x2001) throw new Exception("SendObjectInfo returned 0x" + rc1.ToString("X4"));
                    uint rc2 = MtpWrite(dev, 0x100D, data);
                    if (rc2 != 0x2001) throw new Exception("SendObject returned 0x" + rc2.ToString("X4"));
                    Console.WriteLine("RESTORE_OK " + args[1] + " (" + data.Length + " bytes)");
                    return 0;
                }
                if (cmd == "rawconv" && args.Length >= 3) {
                    string rafPath = args[1];
                    string outPath = args[2];
                    string d185In = null, d185Dump = null;
                    bool preview = args.Contains("--preview");
                    for (int i = 3; i < args.Length - 1; i++) {
                        if (args[i] == "--d185") d185In = args[i + 1];
                        else if (args[i] == "--dump-d185") d185Dump = args[i + 1];
                    }
                    byte[] raf = File.ReadAllBytes(rafPath);
                    Console.WriteLine("Uploading RAF (" + raf.Length + " bytes)...");
                    uint rc = MtpWrite(dev, 0x900C, BuildRawObjectInfo((uint)raf.Length), 0, 0, 0);
                    if (rc != 0x2001) throw new Exception("0x900C SendObjectInfo returned 0x" + rc.ToString("X4"));
                    rc = MtpWrite(dev, 0x900D, raf);
                    if (rc != 0x2001) throw new Exception("0x900D SendObject2 returned 0x" + rc.ToString("X4"));

                    byte[] curD185 = MtpRead(dev, 0x1015, out rc, 0xD185);
                    Console.WriteLine("Read 0xD185 (" + curD185.Length + " bytes, rc=0x" + rc.ToString("X4") + ")");
                    if (!string.IsNullOrEmpty(d185Dump)) File.WriteAllBytes(d185Dump, curD185);

                    if (!string.IsNullOrEmpty(d185In)) {
                        byte[] newD185 = File.ReadAllBytes(d185In);
                        rc = MtpWrite(dev, 0x1016, newD185, 0xD185);
                        if (rc != 0x2001) throw new Exception("SetProp(0xD185) returned 0x" + rc.ToString("X4"));
                        Console.WriteLine("Applied 0xD185 profile (" + newD185.Length + " bytes)");
                    }

                    Console.WriteLine("Starting RAW conversion (" + (preview ? "preview" : "full") + ")...");
                    rc = MtpWrite(dev, 0x1016, BitConverter.GetBytes((ushort)(preview ? 0 : 1)), 0xD183);
                    if (rc != 0x2001) throw new Exception("SetProp(0xD183) returned 0x" + rc.ToString("X4"));

                    uint handle = 0;
                    for (int t = 0; t < 60; t++) {
                        Thread.Sleep(250);
                        byte[] hBytes = MtpRead(dev, 0x1007, out rc, 0xFFFFFFFF, 0, 0);
                        if (rc == 0x2001 && hBytes.Length >= 8) {
                            uint n = BitConverter.ToUInt32(hBytes, 0);
                            if (n > 0) {
                                handle = BitConverter.ToUInt32(hBytes, 4);
                                break;
                            }
                        }
                    }
                    if (handle == 0) throw new Exception("Timed out waiting for converted image handle.");
                    byte[] img = MtpRead(dev, 0x1009, out rc, handle);
                    if (rc != 0x2001) throw new Exception("GetObject(0x" + handle.ToString("X") + ") returned 0x" + rc.ToString("X4"));
                    File.WriteAllBytes(outPath, img);
                    MtpNoData(dev, 0x100B, handle);
                    Console.WriteLine("RAWCONV_OK " + outPath + " (" + img.Length + " bytes)");
                    return 0;
                }
                Console.WriteLine("Unknown command: " + cmd);
                return 1;
            } finally {
                try { dev.Close(); } catch { }
            }
        } catch (Exception ex) {
            Console.WriteLine("ERROR: " + ex.Message);
            return 1;
        }
    }
}
