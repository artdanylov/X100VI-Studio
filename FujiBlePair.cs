using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using Windows.Devices.Bluetooth;
using Windows.Devices.Bluetooth.Advertisement;
using Windows.Devices.Bluetooth.GenericAttributeProfile;
using Windows.Devices.Enumeration;
using Windows.Foundation;
using Windows.Storage.Streams;

class Program {
    [ComImport, Guid("905a0fef-bc53-11df-8c49-001e4fc686da"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IBufferByteAccess {
        IntPtr Buffer();
    }

    static readonly object GattLock = new object();
    static volatile bool _needTimeSync = false;
    static volatile bool _needGeoSync = false;
    static volatile bool _wifiApReadySeen = false;

    static byte[] ToBytes(IBuffer buf) {
        if (buf == null || buf.Length == 0) return new byte[0];
        var access = (IBufferByteAccess)buf;
        IntPtr ptr = access.Buffer();
        byte[] data = new byte[buf.Length];
        Marshal.Copy(ptr, data, 0, data.Length);
        return data;
    }

    static IBuffer MakeBuffer(byte[] data) {
        var dw = new DataWriter();
        dw.WriteBytes(data);
        return dw.DetachBuffer();
    }

    static string _clientName = "X100VI-PC";
    static double _geoLat = 0, _geoLon = 0;
    static int _geoAlt = 0;

    static T WaitOp<T>(IAsyncOperation<T> op, int timeoutMs = 30000) {
        var mre = new ManualResetEventSlim(false);
        op.Completed = (info, status) => mre.Set();
        if (!mre.Wait(timeoutMs)) {
            try { op.Cancel(); } catch { }
            throw new TimeoutException("WinRT operation timed out after " + timeoutMs + " ms");
        }
        return op.GetResults();
    }

    static byte[] BuildTimeBytes() {
        var now = DateTime.Now;
        return new byte[] {
            (byte)(now.Year & 0xFF), (byte)((now.Year >> 8) & 0xFF),
            (byte)now.Month, (byte)now.Day, (byte)now.Hour, (byte)now.Minute, (byte)now.Second
        };
    }

    static void SendTimeSync(IReadOnlyList<GattDeviceService> services) {
        try {
            lock (GattLock) {
                var svc3 = services.FirstOrDefault(x => x.Uuid == new Guid("e872b11f-d526-4ae1-9bb4-89a99d48fa59"));
                if (svc3 == null) return;
                var chTime = WaitOp(svc3.GetCharacteristicsForUuidAsync(new Guid("b9bfd37f-ccad-4d36-a1ee-018e792b3edf"), BluetoothCacheMode.Cached)).Characteristics.FirstOrDefault();
                if (chTime != null) {
                    var wr = WaitOp(chTime.WriteValueWithResultAsync(MakeBuffer(BuildTimeBytes())));
                    Console.WriteLine("Time sync sent (" + wr.Status + ").");
                }
            }
        } catch (Exception ex) {
            Console.WriteLine("Time sync err: " + ex.Message);
        }
    }

    static void SendGeoSync(IReadOnlyList<GattDeviceService> services) {
        try {
            lock (GattLock) {
                var geoSvc = services.FirstOrDefault(x => x.Uuid == new Guid("3b46ec2b-48ba-41fd-b1b8-ed860b60d22b"));
                if (geoSvc == null) return;
                var chGeo = WaitOp(geoSvc.GetCharacteristicsForUuidAsync(new Guid("0f36ec14-29e5-411a-a1b6-64ee8383f090"), BluetoothCacheMode.Cached)).Characteristics.FirstOrDefault();
                if (chGeo != null) {
                    // 23-byte geotag_t: int32 lat, int32 lon, int32 alt (deg * 1e7, metres), 4-byte pad, 7-byte time
                    var pkt = new byte[23];
                    System.Buffer.BlockCopy(BitConverter.GetBytes((int)Math.Round(_geoLat * 10000000.0)), 0, pkt, 0, 4);
                    System.Buffer.BlockCopy(BitConverter.GetBytes((int)Math.Round(_geoLon * 10000000.0)), 0, pkt, 4, 4);
                    System.Buffer.BlockCopy(BitConverter.GetBytes(_geoAlt), 0, pkt, 8, 4);
                    var tBytes = BuildTimeBytes();
                    System.Buffer.BlockCopy(tBytes, 0, pkt, 16, 7);
                    var wr = WaitOp(chGeo.WriteValueWithResultAsync(MakeBuffer(pkt)));
                    Console.WriteLine("Geo sync sent (" + wr.Status + ") lat=" + _geoLat.ToString("F6", System.Globalization.CultureInfo.InvariantCulture) + " lon=" + _geoLon.ToString("F6", System.Globalization.CultureInfo.InvariantCulture) + " alt=" + _geoAlt + ".");
                }
            }
        } catch (Exception ex) {
            Console.WriteLine("Geo sync err: " + ex.Message);
        }
    }

    static string ReadCharString(IReadOnlyList<GattDeviceService> services, string svcUuid, string chrUuid) {
        try {
            var svc = services.FirstOrDefault(x => x.Uuid == new Guid(svcUuid));
            if (svc == null) return "";
            var ch = WaitOp(svc.GetCharacteristicsForUuidAsync(new Guid(chrUuid), BluetoothCacheMode.Cached), 3000).Characteristics.FirstOrDefault();
            if (ch == null) return "";
            var rr = WaitOp(ch.ReadValueAsync(BluetoothCacheMode.Cached), 3000);
            if (rr.Status != GattCommunicationStatus.Success) return "";
            var raw = ToBytes(rr.Value);
            var sb = new StringBuilder(raw.Length);
            foreach (byte b in raw) {
                if (b == 0) break;
                if (b >= 0x20 && b <= 0x7E) sb.Append((char)b);
            }
            return sb.ToString().Trim();
        } catch {
            return "";
        }
    }

    static void ReadDeviceInfo(IReadOnlyList<GattDeviceService> services) {
        lock (GattLock) {
            string dis = "0000180a-0000-1000-8000-00805f9b34fb";
            string lensSvc = "15ca59fe-620c-464d-a987-223fab660cde";
            string model = ReadCharString(services, dis, "00002a24-0000-1000-8000-00805f9b34fb");
            string serial = ReadCharString(services, dis, "00002a25-0000-1000-8000-00805f9b34fb");
            string fw = ReadCharString(services, dis, "00002a26-0000-1000-8000-00805f9b34fb");
            string hw = ReadCharString(services, dis, "00002a27-0000-1000-8000-00805f9b34fb");
            string lens = ReadCharString(services, lensSvc, "68887a7a-10a7-4a4a-aadd-6f9db1abaa0e").Trim('-', ' ');
            string lensFw = ReadCharString(services, lensSvc, "621a98d8-6314-4c3e-a683-eea1d6166606").Trim('-', ' ');
            Console.WriteLine("DEVINFO model=" + model + " | fw=" + fw + " | serial=" + serial + " | hw=" + hw + (lens.Length > 0 ? " | lens=" + lens + (lensFw.Length > 0 ? " (" + lensFw + ")" : "") : ""));
        }
    }

    static bool SubscribeAll(IReadOnlyList<GattDeviceService> services) {
        var subs = new Tuple<string, string, GattClientCharacteristicConfigurationDescriptorValue>[] {
            Tuple.Create("4c0020fe-f3b6-40de-acc9-77d129067b14", "a68e3f66-0fcc-4395-8d4c-aa980b5877fa", GattClientCharacteristicConfigurationDescriptorValue.Indicate),
            Tuple.Create("4c0020fe-f3b6-40de-acc9-77d129067b14", "bd17ba04-b76b-4892-a545-b73ba1f74dae", GattClientCharacteristicConfigurationDescriptorValue.Indicate),
            Tuple.Create("4c0020fe-f3b6-40de-acc9-77d129067b14", "f9150137-5d40-4801-a8dc-f7fc5b01da50", GattClientCharacteristicConfigurationDescriptorValue.Notify),
            Tuple.Create("4c0020fe-f3b6-40de-acc9-77d129067b14", "ad06c7b7-f41a-46f4-a29a-712055319122", GattClientCharacteristicConfigurationDescriptorValue.Notify),
            Tuple.Create("4c0020fe-f3b6-40de-acc9-77d129067b14", "e6692c5c-b7cd-44f4-95fc-eda07ce32560", GattClientCharacteristicConfigurationDescriptorValue.Notify),
            Tuple.Create("4e941240-d01d-46b9-a5ea-67636806830b", "bf6dc9cf-3606-4ec9-a4c8-d77576e93ea4", GattClientCharacteristicConfigurationDescriptorValue.Notify),
            Tuple.Create("4e941240-d01d-46b9-a5ea-67636806830b", "75823784-fbb7-4b71-abae-cd9a34072e3c", GattClientCharacteristicConfigurationDescriptorValue.Notify),
            Tuple.Create("4e941240-d01d-46b9-a5ea-67636806830b", "aab609c4-94dd-4d89-bc60-665d5090b828", GattClientCharacteristicConfigurationDescriptorValue.Notify),
            Tuple.Create("4e941240-d01d-46b9-a5ea-67636806830b", "2a125640-706d-4dd1-b420-c0f4ab93c361", GattClientCharacteristicConfigurationDescriptorValue.Notify),
            Tuple.Create("4e941240-d01d-46b9-a5ea-67636806830b", "82a9f452-c5ce-4ef5-8203-3fc9a47f8171", GattClientCharacteristicConfigurationDescriptorValue.Notify),
            Tuple.Create("4e941240-d01d-46b9-a5ea-67636806830b", "deef7187-3f43-4364-9e22-11a8c8a15951", GattClientCharacteristicConfigurationDescriptorValue.Notify),
            Tuple.Create("4e941240-d01d-46b9-a5ea-67636806830b", "c95d91ae-b247-4d6d-8661-7dd5d6a0f85b", GattClientCharacteristicConfigurationDescriptorValue.Notify),
            Tuple.Create("804daa8e-ffeb-4ab3-8e75-6edd7303208d", "7170fd5a-56d9-4c19-b043-7a7047d8e1a0", GattClientCharacteristicConfigurationDescriptorValue.Notify)
        };

        var svcChars = new Dictionary<string, IReadOnlyList<GattCharacteristic>>();
        foreach (var svcUuid in new[] { "4c0020fe-f3b6-40de-acc9-77d129067b14", "4e941240-d01d-46b9-a5ea-67636806830b", "804daa8e-ffeb-4ab3-8e75-6edd7303208d" }) {
            var svc = services.FirstOrDefault(x => x.Uuid == new Guid(svcUuid));
            if (svc == null) {
                Console.WriteLine("Missing service: " + svcUuid);
                continue;
            }
            for (int tryIdx = 1; tryIdx <= 3; tryIdx++) {
                var cMode = tryIdx <= 2 ? BluetoothCacheMode.Uncached : BluetoothCacheMode.Cached;
                try {
                    var chs = WaitOp(svc.GetCharacteristicsAsync(cMode), 6000);
                    if (chs.Status == GattCommunicationStatus.Success && chs.Characteristics.Count > 0) {
                        svcChars[svcUuid] = chs.Characteristics;
                        break;
                    }
                    Console.WriteLine("GetCharacteristics failed for " + svcUuid + " (try " + tryIdx + "): " + chs.Status);
                } catch (Exception ex) {
                    Console.WriteLine("GetCharacteristics err for " + svcUuid + " (try " + tryIdx + "): " + ex.Message);
                }
                if (tryIdx < 3) Thread.Sleep(350);
            }
        }

        if (!svcChars.ContainsKey("4c0020fe-f3b6-40de-acc9-77d129067b14")) {
            Console.WriteLine("Critical GATT service 4c0020fe unavailable - aborting session for clean retry.");
            return false;
        }

        int subOkCount = 0;
        foreach (var sub in subs) {
            IReadOnlyList<GattCharacteristic> list;
            if (!svcChars.TryGetValue(sub.Item1, out list)) continue;
            var ch = list.FirstOrDefault(x => x.Uuid == new Guid(sub.Item2));
            if (ch == null) continue;
            string shortId = sub.Item2.Substring(0, 8);
            ch.ValueChanged += (s, e) => {
                var b = ToBytes(e.CharacteristicValue);
                string hex = BitConverter.ToString(b);
                Console.WriteLine("NOTIFY [" + shortId + "]: " + hex);
                if (shortId == "f9150137") {
                    _needTimeSync = true;
                } else if (shortId == "ad06c7b7" && b.Length >= 1 && b[0] == 0x01) {
                    _needGeoSync = true;
                } else if (shortId == "a68e3f66" && b.Length >= 1 && b[0] == 0x01) {
                    _wifiApReadySeen = true;
                }
            };
            for (int cTry = 1; cTry <= 2; cTry++) {
                try {
                    var res = WaitOp(ch.WriteClientCharacteristicConfigurationDescriptorAsync(sub.Item3), 5000);
                    Console.WriteLine("Sub " + shortId + ": " + res);
                    if (res == GattCommunicationStatus.Success) {
                        subOkCount++;
                        break;
                    }
                } catch (Exception ex) {
                    Console.WriteLine("Sub " + shortId + " err: " + ex.Message);
                }
                if (cTry == 1) Thread.Sleep(250);
            }
        }

        // Always perform initial time + geo sync so camera never rejects Wi-Fi AP trigger on reconnects
        _needTimeSync = false;
        SendTimeSync(services);
        _needGeoSync = false;
        SendGeoSync(services);

        IReadOnlyList<GattCharacteristic> notxChars;
        if (svcChars.TryGetValue("4e941240-d01d-46b9-a5ea-67636806830b", out notxChars)) {
            var chGeo = notxChars.FirstOrDefault(x => x.Uuid == new Guid("c95d91ae-b247-4d6d-8661-7dd5d6a0f85b"));
            if (chGeo != null) {
                try {
                    var wr = WaitOp(chGeo.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x0A, 0x00 })));
                    Console.WriteLine("Geotag interval write: " + wr.Status);
                } catch (Exception ex) {
                    Console.WriteLine("Geotag interval err: " + ex.Message);
                }
            }
        }
        return subOkCount >= 3;
    }

    static void DoWifi(IReadOnlyList<GattDeviceService> services, byte mode = 0x04) {
        lock (GattLock) {
            if (_needTimeSync) {
                _needTimeSync = false;
                SendTimeSync(services);
            }
            if (_needGeoSync) {
                _needGeoSync = false;
                SendGeoSync(services);
            }
            _wifiApReadySeen = false;

            var notx = services.FirstOrDefault(x => x.Uuid == new Guid("4e941240-d01d-46b9-a5ea-67636806830b"));
            if (notx != null) {
                var chSsid = WaitOp(notx.GetCharacteristicsForUuidAsync(new Guid("bf6dc9cf-3606-4ec9-a4c8-d77576e93ea4"), BluetoothCacheMode.Cached)).Characteristics.FirstOrDefault();
                var chPass = WaitOp(notx.GetCharacteristicsForUuidAsync(new Guid("e809256a-915c-4967-92e8-53b7d4cad213"), BluetoothCacheMode.Cached)).Characteristics.FirstOrDefault();
                if (chSsid != null) {
                    var rr = WaitOp(chSsid.ReadValueAsync(BluetoothCacheMode.Uncached));
                    if (rr.Status == GattCommunicationStatus.Success)
                        Console.WriteLine("WiFi SSID: " + Encoding.ASCII.GetString(ToBytes(rr.Value)).TrimEnd('\0'));
                }
                if (chPass != null) {
                    var rr = WaitOp(chPass.ReadValueAsync(BluetoothCacheMode.Uncached));
                    if (rr.Status == GattCommunicationStatus.Success)
                        Console.WriteLine("WiFi PASS: " + Encoding.ASCII.GetString(ToBytes(rr.Value)).TrimEnd('\0'));
                }
            }

            var shutSvc = services.FirstOrDefault(x => x.Uuid == new Guid("6514eb81-4e8f-458d-aa2a-e691336cdfac"));
            GattCharacteristic chShut = null;
            GattCharacteristic chWifi = null;
            if (shutSvc != null) {
                chShut = WaitOp(shutSvc.GetCharacteristicsForUuidAsync(new Guid("7fcf49c6-4ff0-4777-a03d-1a79166af7a8"), BluetoothCacheMode.Cached)).Characteristics.FirstOrDefault();
                chWifi = WaitOp(shutSvc.GetCharacteristicsForUuidAsync(new Guid("600655e6-3637-42f1-8fb2-44efc5c63b13"), BluetoothCacheMode.Cached)).Characteristics.FirstOrDefault();
                if (chShut != null) {
                    WaitOp(chShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x01, 0x00 })));
                    WaitOp(chShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x00, 0x00 })));
                }
                Thread.Sleep(400);
                if (chWifi != null) {
                    Console.WriteLine("Triggering WiFi AP (mode=0x" + mode.ToString("X2") + ")...");
                    var wr = WaitOp(chWifi.WriteValueWithResultAsync(MakeBuffer(new byte[] { mode, 0x00 })));
                    Console.WriteLine("WiFi trigger write: " + wr.Status);
                }
            }

            // Fast busy check (from libfuji NOT9 82a9f452): 0x00 = camera busy (menu/playback)
            if (notx != null) {
                try {
                    Thread.Sleep(200);
                    var chBusy = WaitOp(notx.GetCharacteristicsForUuidAsync(new Guid("82a9f452-c5ce-4ef5-8203-3fc9a47f8171"), BluetoothCacheMode.Cached)).Characteristics.FirstOrDefault();
                    if (chBusy != null) {
                        var rb = WaitOp(chBusy.ReadValueAsync(BluetoothCacheMode.Uncached));
                        if (rb.Status == GattCommunicationStatus.Success) {
                            var bb = ToBytes(rb.Value);
                            if (bb.Length >= 1 && bb[0] == 0x00) {
                                Console.WriteLine("WIFI_BUSY camera is busy (exit menu/playback to shooting screen)");
                                return;
                            }
                        }
                    }
                } catch { }
            }

            var confSvc = services.FirstOrDefault(x => x.Uuid == new Guid("4c0020fe-f3b6-40de-acc9-77d129067b14"));
            var chInd1 = confSvc != null ? WaitOp(confSvc.GetCharacteristicsForUuidAsync(new Guid("a68e3f66-0fcc-4395-8d4c-aa980b5877fa"), BluetoothCacheMode.Cached)).Characteristics.FirstOrDefault() : null;
            int zeroPolls = 0;
            for (int i = 0; i < 28 && !_wifiApReadySeen; i++) {
                Thread.Sleep(500);
                if (_wifiApReadySeen || chInd1 == null) continue;
                try {
                    var rr = WaitOp(chInd1.ReadValueAsync(BluetoothCacheMode.Uncached));
                    if (rr.Status == GattCommunicationStatus.Success) {
                        var b = ToBytes(rr.Value);
                        string hex = BitConverter.ToString(b);
                        Console.WriteLine("POLL [a68e3f66]: " + hex);
                        if (b.Length >= 1 && b[0] == 0x01) {
                            _wifiApReadySeen = true;
                            Console.WriteLine("NOTIFY [a68e3f66]: " + hex);
                            break;
                        }
                        if (b.Length >= 2 && b[0] == 0x00 && b[1] == 0x00) {
                            zeroPolls++;
                            if (zeroPolls == 4 && chWifi != null) {
                                Console.WriteLine("Camera AP still 00-00 — syncing time and re-triggering once...");
                                SendTimeSync(services);
                                SendGeoSync(services);
                                if (chShut != null) {
                                    WaitOp(chShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x01, 0x00 })));
                                    WaitOp(chShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x00, 0x00 })));
                                }
                                Thread.Sleep(300);
                                WaitOp(chWifi.WriteValueWithResultAsync(MakeBuffer(new byte[] { mode, 0x00 })));
                            } else if (zeroPolls >= 9) {
                                Console.WriteLine("WIFI_NOT_READY camera refused Wi-Fi AP (00-00 — wake camera to shooting screen)");
                                return;
                            }
                        } else {
                            zeroPolls = 0;
                        }
                        // Only fallback-retry if caller used non-0x04 mode (e.g. 0x03) and camera stayed 00-80
                        if (i == 7 && mode != 0x04 && chWifi != null) {
                            byte retryMode = 0x04;
                            Console.WriteLine("Fallback WiFi AP trigger (mode=0x" + retryMode.ToString("X2") + ")...");
                            if (_needGeoSync) { _needGeoSync = false; SendGeoSync(services); }
                            Thread.Sleep(150);
                            WaitOp(chWifi.WriteValueWithResultAsync(MakeBuffer(new byte[] { retryMode, 0x00 })));
                        }
                    }
                } catch { }
            }
            if (!_wifiApReadySeen) Console.WriteLine("WIFI_TIMEOUT camera AP did not report ready");
        }
    }

    static void ReadWindowsLocation() {
        try {
            var access = WaitOp(Windows.Devices.Geolocation.Geolocator.RequestAccessAsync(), 15000);
            if (access != Windows.Devices.Geolocation.GeolocationAccessStatus.Allowed) {
                Console.WriteLine("Geoloc err: Windows location access " + access);
                return;
            }
            var gl = new Windows.Devices.Geolocation.Geolocator();
            var pos = WaitOp(gl.GetGeopositionAsync(), 20000);
            var p = pos.Coordinate.Point.Position;
            _geoLat = p.Latitude; _geoLon = p.Longitude; _geoAlt = (int)Math.Round(p.Altitude);
            Console.WriteLine("GEOLOC " + _geoLat.ToString("F6", System.Globalization.CultureInfo.InvariantCulture) + " " + _geoLon.ToString("F6", System.Globalization.CultureInfo.InvariantCulture) + " " + _geoAlt);
        } catch (Exception ex) {
            Console.WriteLine("Geoloc err: " + ex.Message);
        }
    }

    static void SendShutterAction(IReadOnlyList<GattDeviceService> services, string action) {
        lock (GattLock) {
            var shutSvc = services.FirstOrDefault(x => x.Uuid == new Guid("6514eb81-4e8f-458d-aa2a-e691336cdfac"));
            if (shutSvc == null) return;
            var chs = WaitOp(shutSvc.GetCharacteristicsAsync(BluetoothCacheMode.Cached));
            var cShut = chs.Characteristics.FirstOrDefault(x => x.Uuid == new Guid("7fcf49c6-4ff0-4777-a03d-1a79166af7a8"));
            if (cShut == null) return;

            if (action == "focus") {
                Console.WriteLine("BLE Focus down...");
                WaitOp(cShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x01, 0x00 })));
                var wr = WaitOp(cShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x03, 0x00 })));
                Console.WriteLine("Focus held (" + wr.Status + ")");
            } else if (action == "bulb_start") {
                Console.WriteLine("BLE Shutter hold (Bulb/Burst)...");
                WaitOp(cShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x01, 0x00 })));
                var wr = WaitOp(cShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x02, 0x00 })));
                Console.WriteLine("Shutter held (" + wr.Status + ")");
            } else if (action == "release" || action == "bulb_end") {
                Console.WriteLine("BLE Release...");
                WaitOp(cShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x01, 0x00 })));
                var wr = WaitOp(cShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x00, 0x00 })));
                Console.WriteLine("Released (" + wr.Status + ")");
            } else {
                Console.WriteLine("Triggering shutter...");
                WaitOp(cShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x01, 0x00 })));
                var wr = WaitOp(cShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x02, 0x00 })));
                Thread.Sleep(300);
                WaitOp(cShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x01, 0x00 })));
                WaitOp(cShut.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x00, 0x00 })));
                Console.WriteLine("Shutter done! (" + wr.Status + ")");
            }
        }
    }

    static void DownloadBleFile(IReadOnlyList<GattDeviceService> services, string kind, string outPath) {
        // Ported from petabyt/libfuji (lib/bluetooth.c) + tiredboffin/fffw (gatt-ad14d4.yaml)
        lock (GattLock) {
            var shutSvc = services.FirstOrDefault(x => x.Uuid == new Guid("6514eb81-4e8f-458d-aa2a-e691336cdfac"));
            var fileSvc = services.FirstOrDefault(x => x.Uuid == new Guid("af854c2e-b214-458e-97e2-912c4ecf2cb8"));
            var confSvc = services.FirstOrDefault(x => x.Uuid == new Guid("4c0020fe-f3b6-40de-acc9-77d129067b14"));
            if (shutSvc == null || fileSvc == null) {
                Console.WriteLine("BLE_FILE_ERR " + kind + " missing GATT service");
                return;
            }
            var fileChs = WaitOp(fileSvc.GetCharacteristicsAsync(BluetoothCacheMode.Uncached)).Characteristics;
            var chNotif = fileChs.FirstOrDefault(x => x.Uuid == new Guid("2e27ed9f-5506-41cd-ba48-dac06669ad95"));
            var chMode = fileChs.FirstOrDefault(x => x.Uuid == new Guid("68052e8a-fb91-404f-8847-0eb4be24308c"));
            var chUnk1 = fileChs.FirstOrDefault(x => x.Uuid == new Guid("e3fbbfcf-f326-4b0f-82cf-b00ae1b107a2"));
            var chUnk2 = fileChs.FirstOrDefault(x => x.Uuid == new Guid("051dd980-df9d-4472-a2e1-35811dd24ee1"));
            var chMaxSz = fileChs.FirstOrDefault(x => x.Uuid == new Guid("7f3400fe-17e7-4b80-8a0e-81b0343c1b49"));
            var chInfo = fileChs.FirstOrDefault(x => x.Uuid == new Guid("c922ac69-9480-4348-8f4b-9ee29bc30d1d"));
            var chChunk = fileChs.FirstOrDefault(x => x.Uuid == new Guid("ac0c799a-fa6c-4df5-bbc5-bb95cce7e6ea"));
            if (chMaxSz == null || chInfo == null || chChunk == null) {
                Console.WriteLine("BLE_FILE_ERR " + kind + " missing file transfer characteristics");
                return;
            }
            var readyEv = new ManualResetEventSlim(false);
            if (chNotif != null) {
                chNotif.ValueChanged += (s, e) => {
                    Console.WriteLine("BLE_FILE NOTIFY [2e27ed9f]: " + BitConverter.ToString(ToBytes(e.CharacteristicValue)));
                    readyEv.Set();
                };
                try { WaitOp(chNotif.WriteClientCharacteristicConfigurationDescriptorAsync(GattClientCharacteristicConfigurationDescriptorValue.Notify)); } catch { }
            }
            string indUuid = (kind == "status") ? "2f6cb772-1d69-448e-8819-fe6b5c20b094" : "4b3a413c-230f-42bc-b3ed-b1db2eadee82";
            if (confSvc != null) {
                var chInd = WaitOp(confSvc.GetCharacteristicsForUuidAsync(new Guid(indUuid), BluetoothCacheMode.Uncached)).Characteristics.FirstOrDefault();
                if (chInd != null) {
                    chInd.ValueChanged += (s, e) => {
                        Console.WriteLine("BLE_FILE IND [" + indUuid.Substring(0, 8) + "]: " + BitConverter.ToString(ToBytes(e.CharacteristicValue)));
                        readyEv.Set();
                    };
                    try { WaitOp(chInd.WriteClientCharacteristicConfigurationDescriptorAsync(GattClientCharacteristicConfigurationDescriptorValue.Indicate)); } catch { }
                }
            }
            string cmdUuid = (kind == "status") ? "2674f0b0-f909-4e73-8656-338e9c74457f" : "f1897eb9-a9aa-40f0-8ce6-2fa7915bc459";
            byte[] cmdVal = (kind == "status") ? new byte[] { 0x02, 0x00 } : new byte[] { 0x01, 0x00 };
            var chCmd = WaitOp(shutSvc.GetCharacteristicsForUuidAsync(new Guid(cmdUuid), BluetoothCacheMode.Uncached)).Characteristics.FirstOrDefault();
            if (chCmd == null) {
                Console.WriteLine("BLE_FILE_ERR " + kind + " missing trigger characteristic");
                return;
            }
            var wrCmd = WaitOp(chCmd.WriteValueWithResultAsync(MakeBuffer(cmdVal)));
            Console.WriteLine("BLE file trigger (" + kind + "): " + wrCmd.Status);
            readyEv.Wait(2500);

            if (chMode != null) {
                byte[] modeVal = (kind == "status") ? new byte[] { 0x01, 0x00 } : new byte[] { 0x03, 0x00 };
                try {
                    var wm = WaitOp(chMode.WriteValueWithResultAsync(MakeBuffer(modeVal)));
                    Console.WriteLine("BLE file mode (68052e8a): " + wm.Status);
                } catch { }
                Thread.Sleep(250);
            }
            if (chUnk1 != null) {
                try {
                    var r1 = WaitOp(chUnk1.ReadValueAsync(BluetoothCacheMode.Uncached));
                    if (r1.Status == GattCommunicationStatus.Success)
                        Console.WriteLine("BLE file unk1 (e3fbbfcf): " + BitConverter.ToString(ToBytes(r1.Value)));
                } catch { }
            }
            if (chUnk2 != null) {
                try {
                    WaitOp(chUnk2.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x00, 0x00, 0x00, 0x00 })));
                    Thread.Sleep(200);
                    WaitOp(chUnk2.WriteValueWithResultAsync(MakeBuffer(new byte[] { 0x01, 0x00, 0x00, 0x00 })));
                    Thread.Sleep(250);
                } catch { }
            }
            WaitOp(chMaxSz.WriteValueWithResultAsync(MakeBuffer(BitConverter.GetBytes((uint)0x78))));

            byte[] infoBytes = new byte[0];
            string fname = "";
            uint fsize = 0;
            for (int tries = 0; tries < 10; tries++) {
                var rInfo = WaitOp(chInfo.ReadValueAsync(BluetoothCacheMode.Uncached));
                if (rInfo.Status == GattCommunicationStatus.Success) {
                    infoBytes = ToBytes(rInfo.Value);
                    if (infoBytes.Length >= 44) {
                        fname = Encoding.ASCII.GetString(infoBytes, 0, 40).TrimEnd('\0', ' ');
                        fsize = BitConverter.ToUInt32(infoBytes, 40);
                        if (fsize > 0) break;
                    }
                }
                Thread.Sleep(300);
            }
            Console.WriteLine("BLE file info: name='" + fname + "' size=" + fsize);
            if (fsize == 0 || fsize > 4 * 1024 * 1024) {
                Console.WriteLine("BLE_FILE_ERR " + kind + " invalid filesize=" + fsize);
                return;
            }

            using (var ms = new MemoryStream((int)fsize)) {
                uint offset = 0;
                int guard = 0;
                while (offset < fsize && guard++ < 20000) {
                    var rCh = WaitOp(chChunk.ReadValueAsync(BluetoothCacheMode.Uncached));
                    if (rCh.Status != GattCommunicationStatus.Success) {
                        Console.WriteLine("BLE_FILE_ERR " + kind + " chunk read failed at " + offset + ": " + rCh.Status);
                        return;
                    }
                    var cb = ToBytes(rCh.Value);
                    if (cb.Length < 6) break;
                    uint csize = BitConverter.ToUInt32(cb, 2);
                    int avail = Math.Min((int)csize, cb.Length - 6);
                    if (avail <= 0) break;
                    ms.Write(cb, 6, avail);
                    offset += (uint)avail;
                }
                byte[] data = ms.ToArray();
                if (!string.IsNullOrEmpty(outPath)) {
                    var dir = Path.GetDirectoryName(outPath);
                    if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                    File.WriteAllBytes(outPath, data);
                }
                Console.WriteLine("BLE_FILE " + kind + " " + (fname.Length > 0 ? fname : kind) + " " + data.Length + " " + (outPath ?? ""));
                if (kind == "status" && data.Length > 0 && data.Length < 65536) {
                    string txt = Encoding.UTF8.GetString(data).Replace("\r", "").Replace("\n", " ").Trim();
                    Console.WriteLine("VITALS_JSON " + txt);
                }
            }
        }
    }

    static void Main(string[] args) {
        try {
            RunMain(args);
        } catch (Exception ex) {
            Console.WriteLine("FATAL: " + ex.Message);
        }
    }

    static void RunMain(string[] args) {
        bool doShutter = args.Contains("--shutter");
        bool doUnpair = args.Contains("--unpair");
        bool doWifi = args.Contains("--wifi");
        bool doDaemon = args.Contains("--daemon");
        int scanSeconds = 12;
        int ni = Array.IndexOf(args, "--name");
        if (ni >= 0 && ni + 1 < args.Length && args[ni + 1].Trim().Length > 0) _clientName = args[ni + 1].Trim();
        if (_clientName.Length > 30) _clientName = _clientName.Substring(0, 30);

        var pairedDevs = WaitOp(DeviceInformation.FindAllAsync(BluetoothLEDevice.GetDeviceSelectorFromPairingState(true)));
        var pairedX100List = pairedDevs.Where(d => d.Name != null && d.Name.Contains("X100")).ToList();
        if (doUnpair && pairedX100List.Count > 0) {
            foreach (var pd in pairedX100List) {
                Console.WriteLine("Unpairing old Windows record: " + pd.Name + " (" + pd.Id + ")");
                var ur = WaitOp(pd.Pairing.UnpairAsync());
                Console.WriteLine("  Unpair Result: " + ur.Status);
            }
            pairedX100List.Clear();
        }

        Console.WriteLine("Scanning for X100VI BLE advertisement (" + scanSeconds + "s)...");
        ulong foundAddr = 0;
        var foundEvent = new ManualResetEventSlim(false);
        var watcher = new BluetoothLEAdvertisementWatcher();
        watcher.ScanningMode = BluetoothLEScanningMode.Active;
        watcher.Received += (s, e) => {
            string name = e.Advertisement.LocalName ?? "";
            bool hasFujiMfg = e.Advertisement.ManufacturerData.Any(m => m.CompanyId == 0x04D8);
            if (name.Contains("X100") || hasFujiMfg) {
                Console.WriteLine("Found adv: " + e.BluetoothAddress.ToString("X12") + " name='" + name + "' rssi=" + e.RawSignalStrengthInDBm);
                foundAddr = e.BluetoothAddress;
                foundEvent.Set();
            }
        };
        watcher.Start();
        foundEvent.Wait(scanSeconds * 1000);

        BluetoothLEDevice ble = null;
        if (foundAddr != 0) {
            ble = WaitOp(BluetoothLEDevice.FromBluetoothAddressAsync(foundAddr));
        }
        if ((ble == null || (!doUnpair && !ble.DeviceInformation.Pairing.IsPaired)) && pairedX100List.Count > 0) {
            var pd = pairedX100List.Last();
            Console.WriteLine("Using paired record: " + pd.Name + " (" + pd.Id + ")");
            ble = WaitOp(BluetoothLEDevice.FromIdAsync(pd.Id));
        }

        if (ble == null) {
            watcher.Stop();
            Console.WriteLine("X100VI not found. Make sure camera is ON and Bluetooth is enabled.");
            return;
        }
        Console.WriteLine("Device: " + ble.Name + " | IsPaired=" + ble.DeviceInformation.Pairing.IsPaired);

        if (!ble.DeviceInformation.Pairing.IsPaired) {
            Console.WriteLine("Starting Custom Pairing...");
            var custom = ble.DeviceInformation.Pairing.Custom;
            custom.PairingRequested += (sender, pArgs) => {
                Console.WriteLine("PairingRequested: Kind=" + pArgs.PairingKind + " Pin=" + pArgs.Pin);
                pArgs.Accept();
            };
            var pairRes = WaitOp(custom.PairAsync(
                DevicePairingKinds.ConfirmOnly | DevicePairingKinds.DisplayPin | DevicePairingKinds.ConfirmPinMatch,
                DevicePairingProtectionLevel.Encryption), 120000);
            Console.WriteLine("PairAsync Result: " + pairRes.Status);
        }

        var session = WaitOp(GattSession.FromDeviceIdAsync(ble.BluetoothDeviceId));
        session.MaintainConnection = true;

        GattDeviceServicesResult svcRes = null;
        for (int attempt = 1; attempt <= 4; attempt++) {
            var mode = attempt <= 2 ? BluetoothCacheMode.Uncached : BluetoothCacheMode.Cached;
            svcRes = WaitOp(ble.GetGattServicesAsync(mode));
            Console.WriteLine("GATT Services (try " + attempt + ", " + mode + "): " + svcRes.Status + " | ConnStatus=" + ble.ConnectionStatus);
            if (svcRes.Status == GattCommunicationStatus.Success) break;
            Thread.Sleep(1500);
        }
        watcher.Stop();

        if (svcRes != null && svcRes.Status == GattCommunicationStatus.Success) {
            var pairSvc = svcRes.Services.FirstOrDefault(x => x.Uuid == new Guid("123d8f06-62a1-4935-9322-833c531ee225"));
            if (pairSvc != null) {
                var chs = WaitOp(pairSvc.GetCharacteristicsAsync(BluetoothCacheMode.Uncached));
                var cStatus = chs.Characteristics.FirstOrDefault(x => x.Uuid == new Guid("f557d96b-8284-4667-8793-b971c1deca2a"));
                var cIdent = chs.Characteristics.FirstOrDefault(x => x.Uuid == new Guid("85b9163e-62d1-49ff-a6f5-054b4630d4a1"));
                if (cStatus != null) {
                    var rr = WaitOp(cStatus.ReadValueAsync(BluetoothCacheMode.Uncached));
                    if (rr.Status == GattCommunicationStatus.Success) {
                        var st = ToBytes(rr.Value);
                        Console.WriteLine("Status read: " + BitConverter.ToString(st));
                        if (st.Length == 4) {
                            try {
                                var ack = new byte[] { st[0], st[1], st[2], 0x20 };
                                var wr = WaitOp(cStatus.WriteValueWithResultAsync(MakeBuffer(ack)));
                                Console.WriteLine("Status ack write: " + wr.Status);
                            } catch (Exception ex) {
                                Console.WriteLine("Status ack err: " + ex.Message);
                            }
                        }
                    }
                }
                if (cIdent != null) {
                    try {
                        var wr = WaitOp(cIdent.WriteValueWithResultAsync(MakeBuffer(Encoding.ASCII.GetBytes(_clientName))));
                        Console.WriteLine("Ident write: " + wr.Status);
                    } catch (Exception ex) {
                        Console.WriteLine("Ident err: " + ex.Message);
                    }
                }
                Thread.Sleep(250);
            }

            if (!SubscribeAll(svcRes.Services)) {
                session.Dispose();
                ble.Dispose();
                Environment.Exit(2);
                return;
            }
            ReadDeviceInfo(svcRes.Services);

            if (doWifi) { DoWifi(svcRes.Services); Thread.Sleep(5000); }
            if (doShutter) { SendShutterAction(svcRes.Services, "shutter"); }

            if (doDaemon) {
                Console.WriteLine("READY (commands: shutter, focus, release, bulb_start, bulb_end, geotag [lat lon alt], geoloc, time, wifi, wifi3, vitals [path], backup [path], devinfo, ping, quit)");
                bool daemonRunning = true;
                ble.ConnectionStatusChanged += (s, e) => {
                    Console.WriteLine("STATUS " + (s.ConnectionStatus == BluetoothConnectionStatus.Connected ? "connected" : "disconnected"));
                };
                var keepaliveThread = new Thread(() => {
                    DateTime lostSince = DateTime.MinValue;
                    while (daemonRunning) {
                        Thread.Sleep(10000);
                        if (!daemonRunning) break;
                        if (ble.ConnectionStatus != BluetoothConnectionStatus.Connected) {
                            // MaintainConnection lets Windows re-link by itself; give it 60 s, then exit(3) so the GUI restarts us.
                            if (lostSince == DateTime.MinValue) { lostSince = DateTime.Now; Console.WriteLine("BLE connection lost (waiting for Windows to reconnect)..."); }
                            else if ((DateTime.Now - lostSince).TotalSeconds > 60) {
                                Console.WriteLine("BLE connection lost for 60 s - exiting.");
                                Console.Out.Flush();
                                Environment.Exit(3);
                            }
                            continue;
                        }
                        if (lostSince != DateTime.MinValue) { lostSince = DateTime.MinValue; Console.WriteLine("BLE connection restored."); _needTimeSync = true; }
                        if (Monitor.TryEnter(GattLock)) {
                            try {
                                if (_needTimeSync) {
                                    _needTimeSync = false;
                                    SendTimeSync(svcRes.Services);
                                }
                                if (_needGeoSync) {
                                    _needGeoSync = false;
                                    SendGeoSync(svcRes.Services);
                                }
                                var confSvc = svcRes.Services.FirstOrDefault(x => x.Uuid == new Guid("4c0020fe-f3b6-40de-acc9-77d129067b14"));
                                if (confSvc != null) {
                                    var ch = WaitOp(confSvc.GetCharacteristicsForUuidAsync(new Guid("a68e3f66-0fcc-4395-8d4c-aa980b5877fa"), BluetoothCacheMode.Cached)).Characteristics.FirstOrDefault();
                                    if (ch != null) WaitOp(ch.ReadValueAsync(BluetoothCacheMode.Uncached));
                                }
                            } catch { } finally {
                                Monitor.Exit(GattLock);
                            }
                        }
                    }
                });
                keepaliveThread.IsBackground = true;
                keepaliveThread.Start();

                string line;
                while ((line = Console.ReadLine()) != null) {
                    var parts = line.Trim().Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
                    if (parts.Length == 0) continue;
                    line = parts[0].ToLowerInvariant();
                    if (line == "quit" || line == "exit") break;
                    try {
                    if (line == "shutter" || line == "focus" || line == "release" || line == "bulb_start" || line == "bulb_end")
                        SendShutterAction(svcRes.Services, line);
                    else if (line == "geotag") {
                        var inv = System.Globalization.CultureInfo.InvariantCulture;
                        if (parts.Length >= 3) {
                            _geoLat = double.Parse(parts[1], inv);
                            _geoLon = double.Parse(parts[2], inv);
                            _geoAlt = parts.Length >= 4 ? (int)Math.Round(double.Parse(parts[3], inv)) : 0;
                        }
                        SendGeoSync(svcRes.Services);
                    }
                    else if (line == "geoloc") { ReadWindowsLocation(); SendGeoSync(svcRes.Services); }
                    else if (line == "time") SendTimeSync(svcRes.Services);
                    else if (line == "wifi") DoWifi(svcRes.Services, 0x04);
                    else if (line == "wifi3") DoWifi(svcRes.Services, 0x03);
                    else if (line == "vitals") DownloadBleFile(svcRes.Services, "status", parts.Length >= 2 ? string.Join(" ", parts.Skip(1)) : "");
                    else if (line == "backup") DownloadBleFile(svcRes.Services, "backup", parts.Length >= 2 ? string.Join(" ", parts.Skip(1)) : "x100vi_ble_backup.dat");
                    else if (line == "devinfo") ReadDeviceInfo(svcRes.Services);
                    else if (line == "ping") Console.WriteLine("PONG ConnStatus=" + ble.ConnectionStatus);
                    else Console.WriteLine("Unknown command: " + line);
                    } catch (Exception ex) {
                        Console.WriteLine("Command '" + line + "' error: " + ex.Message);
                    }
                    if (_needTimeSync) {
                        _needTimeSync = false;
                        SendTimeSync(svcRes.Services);
                    }
                    if (_needGeoSync) {
                        _needGeoSync = false;
                        SendGeoSync(svcRes.Services);
                    }
                }
                daemonRunning = false;
            } else {
                Thread.Sleep(1500);
            }
        }

        session.Dispose();
        ble.Dispose();
    }
}
