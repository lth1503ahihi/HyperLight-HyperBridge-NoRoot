package com.android.internal.penguinos;

import android.content.ContentResolver;
import android.content.Context;
import android.graphics.RenderEffect;
import android.graphics.RuntimeShader;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.view.View;

public final class SoftGlassHook {
    private static final int TAG_EXTERNAL = 0x484C5347;
    private static final int TAG_LIQUID = 0x484C4C47;
    private static final Uri CALL_URI = Uri.parse("content://com.kiminonawa.HyperLight.provider.softglass");
    private static final long DEFAULT_SLOT_MASK = 0x0000001FFFFFC4FFL;
    private static final float[] DEFAULT_BASE = new float[] {
        0.67f, 0.16f, 0.09f, 0.0f, 0.24f, 1.4f, -0.02f, 0.30f, 0.6f, 1.0f,
        0.03f, 1.0f, 1.0f, 1.0f, 0.10f, 0.2f, 0.3f, 1.0f, 1.0f, 72.0f,
        3.8f, 80.0f, 800.0f, 1.2f, 1.0f, -0.4f, 0.6f, -0.8f, 1.4f, 0.7f,
        0.8f, 1.15f, 4.0f, 2.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f,
        0.0f, 0.0f
    };

    private static final String LG_SHADER =
        "uniform shader contents;" +
        "uniform float2 iResolution;" +
        "uniform float refractAmt;" +
        "uniform float chromaAmt;" +
        "uniform float strokeAlpha;" +
        "half4 main(float2 fragCoord) {" +
        "  float2 uv = fragCoord / max(iResolution, float2(1.0));" +
        "  float2 edge = min(uv, 1.0 - uv);" +
        "  float edgeDist = min(edge.x * iResolution.x, edge.y * iResolution.y);" +
        "  float rim = clamp(1.0 - edgeDist / 28.0, 0.0, 1.0);" +
        "  float2 dir = normalize(uv - 0.5 + float2(0.0001));" +
        "  float2 disp = dir * (rim * rim * refractAmt);" +
        "  half4 cr = contents.eval(fragCoord + disp * (1.0 + chromaAmt));" +
        "  half4 cg = contents.eval(fragCoord + disp);" +
        "  half4 cb = contents.eval(fragCoord + disp * (1.0 - chromaAmt));" +
        "  half4 col = half4(cr.r, cg.g, cb.b, cg.a);" +
        "  float highlight = smoothstep(3.5, 0.0, edgeDist) * strokeAlpha;" +
        "  float sheen = pow(rim, 3.0) * 0.14;" +
        "  col.rgb += half3(highlight + sheen);" +
        "  return col;" +
        "}";

    private static volatile long sLastCheckMs = 0L;
    private static volatile long sCachedRev = -1L;
    private static volatile boolean sEnabled = false;
    private static volatile boolean sLiquidEnabled = false;
    private static volatile boolean sUnify = false;
    private static volatile long sSlotMask = DEFAULT_SLOT_MASK;
    private static volatile float[] sOffsets = new float[42];
    private static volatile float[] sBase = DEFAULT_BASE;
    private static volatile int sGlassBlurPct = 100;
    private static volatile int sBgBlurPct = 100;
    private static volatile float sBgBrightDefault = 0f;
    private static volatile boolean sTintOn = false;
    private static volatile int sTintColor = 0xFFFFFFFF;
    private static volatile float sTintStr = 0f;

    private static void ensureLoaded(Context ctx) {
        try {
            long now = SystemClock.uptimeMillis();
            if ((now - sLastCheckMs) < 1500L) return;
            sLastCheckMs = now;
            if (ctx == null) return;
            ContentResolver cr = ctx.getContentResolver();
            if (cr == null) return;

            Bundle revB = cr.call(CALL_URI, "get_revision", null, null);
            if (revB == null) return;
            boolean en = revB.getBoolean("soft_glass_enabled", false);
            boolean lg = revB.getBoolean("liquid_glass_enabled", false);
            long rev = revB.getLong("revision", 0L);
            if (rev == sCachedRev && en == sEnabled && lg == sLiquidEnabled) return;

            if (!en && !lg) {
                sEnabled = false;
                sLiquidEnabled = false;
                sCachedRev = rev;
                Log.i("SoftGlassHook", "loaded rev=" + rev + " sfg=false lg=false");
                return;
            }

            Bundle snap = cr.call(CALL_URI, "get_snapshot", null, null);
            if (snap == null) return;
            float[] off = snap.getFloatArray("slot_offsets");
            if (off == null || off.length < 42) off = new float[42];
            float[] base = snap.getFloatArray("unified_base_params");
            if (base == null || base.length < 42) base = DEFAULT_BASE;

            Bundle scene = snap.getBundle("scene_brightness");
            float bgDef = scene != null ? scene.getFloat("default", off[34]) : off[34];

            Bundle nTint = snap.getBundle("tint_notification");
            boolean tintOn = nTint != null && nTint.getBoolean("enabled", false);
            int tintCol = nTint != null ? nTint.getInt("color", 0xFFFFFFFF) : 0xFFFFFFFF;
            float tintStr = nTint != null ? nTint.getFloat("strength", 0f) : 0f;

            sSlotMask = snap.getLong("slot_mask", DEFAULT_SLOT_MASK);
            sOffsets = off;
            sBase = base;
            sUnify = snap.getBoolean("unify_enabled", false);
            sGlassBlurPct = snap.getInt("glass_blur_percent", 100);
            sBgBlurPct = snap.getInt("background_blur_percent", 100);
            sBgBrightDefault = bgDef;
            sTintOn = tintOn && tintStr > 0f;
            sTintColor = tintCol;
            sTintStr = tintStr;
            sEnabled = snap.getBoolean("soft_glass_enabled", en);
            sLiquidEnabled = snap.getBoolean("liquid_glass_enabled", lg);
            sCachedRev = snap.getLong("revision", rev);
            Log.i("SoftGlassHook", "loaded rev=" + sCachedRev + " sfg=" + sEnabled + " lg=" + sLiquidEnabled + " gblur=" + sGlassBlurPct + " bblur=" + sBgBlurPct);
        } catch (Throwable ignored) {}
    }

    private static void updateLiquidEffect(View view) {
        try {
            if (!sLiquidEnabled) {
                if (view.getTag(TAG_LIQUID) != null) {
                    view.setRenderEffect(null);
                    view.setTag(TAG_LIQUID, null);
                }
                return;
            }
            int w = view.getWidth();
            int h = view.getHeight();
            if (w <= 0 || h <= 0) return;
            String key = sCachedRev + ":" + w + "x" + h;
            if (key.equals(view.getTag(TAG_LIQUID))) return;
            RuntimeShader shader = new RuntimeShader(LG_SHADER);
            shader.setFloatUniform("iResolution", (float) w, (float) h);
            shader.setFloatUniform("refractAmt", 10.0f);
            shader.setFloatUniform("chromaAmt", 0.22f);
            shader.setFloatUniform("strokeAlpha", 0.42f);
            view.setRenderEffect(RenderEffect.createRuntimeShaderEffect(shader, "contents"));
            view.setTag(TAG_LIQUID, key);
        } catch (Throwable ignored) {}
    }

    public static float[] tuneGlass(View view, float[] params) {
        try {
            if (view == null || params == null || params.length < 42) return params;
            if (Boolean.TRUE.equals(view.getTag(TAG_EXTERNAL))) return params;
            ensureLoaded(view.getContext());
            updateLiquidEffect(view);
            if (!sEnabled && !sLiquidEnabled) return params;

            float[] out = new float[params.length];
            System.arraycopy(params, 0, out, 0, params.length);

            if (sLiquidEnabled) {
                float[] base = sBase;
                for (int i = 0; i < 42; i++) out[i] = base[i];
                out[5] = 1.65f;
                out[14] = 0.05f;
                out[19] = 96.0f;
                out[20] = 4.6f;
                out[21] = 115.0f;
                out[23] = 1.6f;
                out[24] = 1.55f;
                out[28] = 2.0f;
                out[29] = 1.0f;
                out[32] = 6.2f;
                out[33] = 2.4f;
                return out;
            }

            long mask = sSlotMask;
            float[] off = sOffsets;
            float[] base = sBase;
            boolean unify = sUnify;
            for (int i = 0; i < 42; i++) {
                if (((mask >>> i) & 1L) == 0L) continue;
                float orig = unify ? base[i] : out[i];
                float sl = off[i];
                out[i] = (orig == 0f) ? sl : orig * (1f + sl / 10f);
            }
            float b34 = base[34];
            float d34 = sBgBrightDefault;
            out[34] = (b34 == 0f) ? d34 : b34 * (1f + d34 / 10f);

            if (sTintOn && sTintStr > 0f) {
                float str = sTintStr;
                if (str > 1f) str = 1f;
                int c = sTintColor;
                float r = ((c >> 16) & 0xFF) / 255f;
                float g = ((c >> 8) & 0xFF) / 255f;
                float b = (c & 0xFF) / 255f;
                out[11] = out[11] + (r - out[11]) * str;
                out[12] = out[12] + (g - out[12]) * str;
                out[13] = out[13] + (b - out[13]) * str;
                out[16] = out[16] + (1f - out[16]) * str;
                out[15] = out[15] + (0f - out[15]) * str;
            }
            return out;
        } catch (Throwable ignored) {
            return params;
        }
    }

    public static int scaleGlassBlur(View view, int radius) {
        try {
            if (view != null) ensureLoaded(view.getContext());
            if (radius <= 0) return radius;
            if (sLiquidEnabled) return Math.max(1, Math.round(radius * 0.75f));
            if (!sEnabled) return radius;
            int pct = sGlassBlurPct;
            if (pct == 100) return radius;
            if (pct <= 0) return 0;
            return Math.max(1, Math.round(radius * pct / 100f));
        } catch (Throwable ignored) {
            return radius;
        }
    }

    public static int scaleBgBlur(View view, int radius) {
        try {
            if (view != null) ensureLoaded(view.getContext());
            if (radius <= 0) return radius;
            if (sLiquidEnabled) return Math.max(1, Math.round(radius * 0.85f));
            if (!sEnabled) return radius;
            int pct = sBgBlurPct;
            if (pct == 100) return radius;
            if (pct <= 0) return 0;
            return Math.max(1, Math.round(radius * pct / 100f));
        } catch (Throwable ignored) {
            return radius;
        }
    }
}
