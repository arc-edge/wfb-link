package com.arcedge.wfblink.gradlesample;

import android.content.Context;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;

/** Product-shaped helper for staging WFB Link session assets in app-private storage. */
public final class WfbLinkAssetProvisioner {
    public static final String ASSET_DIR = "wfb";
    public static final String GS_KEY = "gs.key";
    public static final String FIRMWARE = "rtl8812aefw.bin";
    public static final String MAC_TABLE = "halhwimg8812a_mac.c";
    public static final String BB_TABLE = "halhwimg8812a_bb.c";
    public static final String RF_TABLE = "halhwimg8812a_rf.c";

    public static final String[] INIT_ASSET_NAMES = {
        FIRMWARE, MAC_TABLE, BB_TABLE, RF_TABLE,
    };

    public static final String[] SESSION_ASSET_NAMES = {
        GS_KEY, FIRMWARE, MAC_TABLE, BB_TABLE, RF_TABLE,
    };

    private static final int BUFFER_BYTES = 16 * 1024;

    private WfbLinkAssetProvisioner() {}

    public static File sessionFile(Context context, String name) {
        return new File(context.getFilesDir(), name);
    }

    public static void copyBundledInitAssets(Context context) throws IOException {
        for (String name : INIT_ASSET_NAMES) {
            copyBundledAsset(context, name);
        }
    }

    public static void copyBundledAsset(Context context, String name) throws IOException {
        File output = sessionFile(context, name);
        File parent = output.getParentFile();
        if (parent != null && !parent.exists() && !parent.mkdirs()) {
            throw new IOException("failed to create asset directory " + parent);
        }

        try (InputStream input = context.getAssets().open(ASSET_DIR + "/" + name);
                FileOutputStream out = new FileOutputStream(output, false)) {
            byte[] buffer = new byte[BUFFER_BYTES];
            int read;
            while ((read = input.read(buffer)) >= 0) {
                out.write(buffer, 0, read);
            }
        }

        if (!output.setReadable(true, true)) {
            throw new IOException("failed to make asset readable: " + output);
        }
    }

    public static boolean hasInitAssets(Context context) {
        for (String name : INIT_ASSET_NAMES) {
            if (!sessionFile(context, name).isFile()) {
                return false;
            }
        }
        return true;
    }

    public static boolean hasPairedKey(Context context) {
        return sessionFile(context, GS_KEY).isFile();
    }

    public static void requireSessionAssets(Context context) throws IOException {
        for (String name : SESSION_ASSET_NAMES) {
            File file = sessionFile(context, name);
            if (!file.isFile() || !file.canRead()) {
                throw new IOException("missing readable WFB Link session asset: " + file);
            }
        }
    }
}
