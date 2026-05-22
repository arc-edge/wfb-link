# Android Product App Guide

This guide covers the product-app pieces around the WFB Link Android SDK AAR:
asset provisioning, USB permission, and foreground-service lifecycle. Start
with [Android Consumer Quickstart](android-consumer-quickstart.md) for the short
handoff, then use this page when wiring a real app.

## What The AAR Provides

Release AARs provide:

- Java SDK classes under `com.arcedge.wfblink.sdk`.
- `arm64-v8a/libwfb_android.so`.
- Managed-stream WFB-NG helper executables packaged as native libraries:
  `libwfb_tx_exec.so`, `libwfb_rx_exec.so`, and `libwfb_keygen_exec.so`.

The AAR does not provide product-specific session assets:

- `gs.key`
- `rtl8812aefw.bin`
- `halhwimg8812a_mac.c`
- `halhwimg8812a_bb.c`
- `halhwimg8812a_rf.c`

The app must place those files in app-readable storage before starting a
session and pass the paths through `WfbManagedStreamsConfig`.

## Init Asset Sources

The RTL8812AU init files are derived from external Realtek/RTL8812AU driver
sources. This repository does not vendor or redistribute those sources. Product
releases should make a deliberate licensing and provenance decision before
shipping them.

The current validation reference is `aircrack-ng/rtl8812au` commit
`734485506a30d6237c2deaad666a19f8ca5379f2`. To prepare the files used by the
Android runtime:

```sh
ref=/tmp/wfb-ref-rtl8812au
out=/tmp/wfb-android-assets

git clone https://github.com/aircrack-ng/rtl8812au "$ref"
git -C "$ref" checkout 734485506a30d6237c2deaad666a19f8ca5379f2
mkdir -p "$out"

cargo run -p wfb-radio-diag -- --json extract-firmware \
  --source "$ref/hal/rtl8812a/hal8812a_fw.c" \
  --array array_mp_8812a_fw_nic \
  --out "$out/rtl8812aefw.bin" \
  --overwrite

cp "$ref/hal/phydm/rtl8812a/halhwimg8812a_mac.c" "$out/"
cp "$ref/hal/phydm/rtl8812a/halhwimg8812a_bb.c" "$out/"
cp "$ref/hal/phydm/rtl8812a/halhwimg8812a_rf.c" "$out/"
```

For Android packaging, a simple first integration is to place the init assets
under:

```text
app/src/main/assets/wfb/rtl8812aefw.bin
app/src/main/assets/wfb/halhwimg8812a_mac.c
app/src/main/assets/wfb/halhwimg8812a_bb.c
app/src/main/assets/wfb/halhwimg8812a_rf.c
```

At app startup or before radio start, copy those bundled assets into
`context.getFilesDir()` so the SDK can read ordinary filesystem paths. The
compile-checked Gradle sample includes
`WfbLinkAssetProvisioner.copyBundledInitAssets(context)` for that pattern.

## Key Provisioning

`gs.key` is paired with the Linux peer's `drone.key`; it is not the same file
and should not be compared by hash. A stale or mismatched `gs.key` usually
presents as decrypt failures even when RF counters move.

For bench or manufacturing flows, generate a paired key set with WFB-NG
`wfb_keygen`, install `drone.key` on the peer, and provision `gs.key` into the
Android app's private storage:

```sh
scripts/build-wfb-ng-macos-codec.sh
mkdir -p /tmp/wfb-keys
(cd /tmp/wfb-keys && /path/to/wfb_keygen "$PAIRING_SECRET")
```

For production apps, prefer a pairing or device-management flow that writes
`gs.key` to `context.getFilesDir()` or another app-private path. Do not ship a
shared production `gs.key` as a static APK asset.

Before starting the session, verify all session assets:

```java
WfbLinkAssetProvisioner.copyBundledInitAssets(context);
WfbLinkAssetProvisioner.requireSessionAssets(context);
```

Then pass those paths into the SDK:

```java
String files = context.getFilesDir().getAbsolutePath();

WfbManagedStreamsConfig config =
        WfbManagedStreamsConfig.builder(context, usb)
                .keyPath(files + "/gs.key")
                .initAssets(
                        files + "/rtl8812aefw.bin",
                        files + "/halhwimg8812a_mac.c",
                        files + "/halhwimg8812a_bb.c",
                        files + "/halhwimg8812a_rf.c")
                .build();
```

## USB Permission Flow

The app owns Android USB permission. The SDK starts only after the app has a
granted `UsbDevice`, opens it with `UsbManager.openDevice(...)`, claims the data
interface, and passes the live `UsbDeviceConnection` plus selected bulk endpoint
objects into `WfbUsbHandoff`.

The Gradle sample includes `WfbLinkUsbPermissionController`, which demonstrates
the requested shape:

```java
public final class RadioActivity extends Activity {
    private WfbLinkUsbPermissionController usbPermission;

    @Override
    protected void onStart() {
        super.onStart();
        usbPermission = new WfbLinkUsbPermissionController(this);
        usbPermission.register();
        usbPermission.requestOrStartFirstAvailable();
    }

    @Override
    protected void onStop() {
        usbPermission.unregister();
        super.onStop();
    }
}
```

The controller uses an app-private broadcast action, registers the receiver as
not exported on Android 13+, requests permission through `UsbManager`, and starts
`WfbLinkForegroundService` only after `UsbManager.EXTRA_PERMISSION_GRANTED` is
true.

If your app has its own device picker, call:

```java
usbPermission.requestOrStart(selectedUsbDevice);
```

The sample's supported-device predicate is intentionally narrow:
`0x0bda:0x8812` for the validated RTL8812AU/AWUS036ACH class. Add additional
VID/PID pairs only after validating that endpoint layout, init, RX, and TX still
match the runtime assumptions.

## Foreground Service Lifecycle

Run the radio session from a foreground service, not directly in an Activity.
Android can block loopback UDP for a background app UID; the symptom is usually
`SocketException: Operation not permitted` on app-owned raw UDP sockets.

Manifest shape:

```xml
<uses-feature android:name="android.hardware.usb.host" android:required="true" />
<uses-permission android:name="android.permission.INTERNET" />
<uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
<uses-permission android:name="android.permission.FOREGROUND_SERVICE_CONNECTED_DEVICE" />

<service
    android:name=".WfbLinkForegroundService"
    android:exported="false"
    android:foregroundServiceType="connectedDevice" />
```

The compile-checked `WfbLinkForegroundService` sample owns:

- Foreground notification and connected-device service type.
- `UsbManager.openDevice(...)`.
- RTL8812AU data-interface selection and claim.
- `UsbDeviceConnection` lifetime.
- `WfbManagedStreamsSession` lifetime.
- App-owned raw control uplink and video downlink UDP sockets.
- Cooperative stop, socket close, interface release, and USB close.

Start only after permission is granted:

```java
WfbLinkForegroundService.start(context, device);
```

Stop through the service action so cleanup runs in one place:

```java
WfbLinkForegroundService.requestStop(context);
```

Product UI should bind to the service for status and commands. Keep the service
as the owner of the SDK session and raw UDP sockets; Activities should not keep
their own `UsbDeviceConnection` or session copy.

## Validation Checklist

- Confirm the release AAR in the product APK contains `libwfb_android.so`,
  `libwfb_tx_exec.so`, `libwfb_rx_exec.so`, and `libwfb_keygen_exec.so`.
- Confirm `gs.key` and all four init assets exist in app-private storage before
  `startManagedStreams(...)`.
- Confirm the app requests USB permission with an app-private action and does
  not export the permission receiver.
- Confirm the service starts foreground before long-running USB/radio work.
- Confirm stop closes UDP sockets, requests SDK stop, releases the claimed USB
  interface, and closes `UsbDeviceConnection`.
- Confirm product-mode raw UDP works with `validationTrafficEnabled(false)`.
