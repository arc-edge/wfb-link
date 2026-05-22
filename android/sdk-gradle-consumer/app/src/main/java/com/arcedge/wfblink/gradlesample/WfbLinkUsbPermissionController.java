package com.arcedge.wfblink.gradlesample;

import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbManager;
import android.os.Build;

/** Product-shaped USB permission controller for RTL8812AU-backed WFB Link sessions. */
public final class WfbLinkUsbPermissionController {
    public static final String ACTION_USB_PERMISSION =
            "com.arcedge.wfblink.gradlesample.USB_PERMISSION";
    public static final int REALTEK_USB_VID = 0x0bda;
    public static final int RTL8812AU_USB_PID = 0x8812;

    private final Context context;
    private final UsbManager usbManager;
    private boolean registered;

    private final BroadcastReceiver permissionReceiver =
            new BroadcastReceiver() {
                @Override
                public void onReceive(Context receiverContext, Intent intent) {
                    if (!ACTION_USB_PERMISSION.equals(intent.getAction())) {
                        return;
                    }
                    UsbDevice device = intent.getParcelableExtra(UsbManager.EXTRA_DEVICE);
                    boolean granted =
                            intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false);
                    if (granted && device != null && isSupportedRadio(device)) {
                        WfbLinkForegroundService.start(context, device);
                    }
                }
            };

    public WfbLinkUsbPermissionController(Context context) {
        this.context = context.getApplicationContext();
        this.usbManager = (UsbManager) this.context.getSystemService(Context.USB_SERVICE);
        if (usbManager == null) {
            throw new IllegalStateException("UsbManager is unavailable");
        }
    }

    public void register() {
        if (registered) {
            return;
        }
        IntentFilter filter = new IntentFilter(ACTION_USB_PERMISSION);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            context.registerReceiver(permissionReceiver, filter, Context.RECEIVER_NOT_EXPORTED);
        } else {
            context.registerReceiver(permissionReceiver, filter);
        }
        registered = true;
    }

    public void unregister() {
        if (!registered) {
            return;
        }
        context.unregisterReceiver(permissionReceiver);
        registered = false;
    }

    public boolean requestOrStartFirstAvailable() {
        UsbDevice device = findSupportedRadio();
        if (device == null) {
            return false;
        }
        requestOrStart(device);
        return true;
    }

    public void requestOrStart(UsbDevice device) {
        if (device == null) {
            throw new IllegalArgumentException("USB device is required");
        }
        if (!isSupportedRadio(device)) {
            throw new IllegalArgumentException(
                    "unsupported USB radio "
                            + Integer.toHexString(device.getVendorId())
                            + ":"
                            + Integer.toHexString(device.getProductId()));
        }
        if (usbManager.hasPermission(device)) {
            WfbLinkForegroundService.start(context, device);
            return;
        }
        register();
        usbManager.requestPermission(device, permissionIntent());
    }

    public UsbDevice findSupportedRadio() {
        for (UsbDevice device : usbManager.getDeviceList().values()) {
            if (isSupportedRadio(device)) {
                return device;
            }
        }
        return null;
    }

    public static boolean isSupportedRadio(UsbDevice device) {
        return device != null
                && device.getVendorId() == REALTEK_USB_VID
                && device.getProductId() == RTL8812AU_USB_PID;
    }

    private PendingIntent permissionIntent() {
        Intent intent = new Intent(ACTION_USB_PERMISSION).setPackage(context.getPackageName());
        return PendingIntent.getBroadcast(
                context,
                0,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_MUTABLE);
    }
}
