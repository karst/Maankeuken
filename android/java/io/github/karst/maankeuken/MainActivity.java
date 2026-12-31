package io.github.karst.maankeuken;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import android.text.InputType;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.inputmethod.EditorInfo;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONException;
import org.json.JSONObject;

/** Shows the website of your own server, and passes on what other apps share. */
public class MainActivity extends Activity {
    private static final String ADDRESS = "address";
    private static final String ASKED = "asked_for_notifications";
    static final String ACCOUNTS = "io.github.karst.maankeuken.ACCOUNTS";
    private static final String CHANGE_ADDRESS = "io.github.karst.maankeuken.ADDRESS";
    private static final int CHOOSE_FILE = 1;
    private static final int CHECK_AGAIN = 15_000;

    /** Closes the top sheet of the website, as the back button does in a browser. */
    private static final String CLOSE_SHEET =
            "(() => { const d = [...document.querySelectorAll('dialog[open]')].pop();"
                    + "if (!d) return false;"
                    + "d.dispatchEvent(new Event('cancel', {cancelable: true})); return true; })()";

    private final ExecutorService background = Executors.newSingleThreadExecutor();
    private FrameLayout root;
    private WebView web;
    private ValueCallback<Uri[]> waitingForFile;
    private Uri cameraPhoto;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        root = new FrameLayout(this);
        root.setBackgroundColor(getColor(R.color.background));
        setContentView(root);
        fitBetweenTheBars();

        web = new WebView(this);
        setUpWebsite();
        root.addView(web);

        if (address() == null) {
            showAddress(null);
        } else if (state == null) {
            open(getIntent());
        } else if (web.restoreState(state) == null) {
            web.loadUrl(address() + "/");
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (address() == null) showAddress(null);
        else open(intent);
    }

    @Override
    protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        web.saveState(state);
    }

    @Override
    protected void onResume() {
        super.onResume();
        root.post(checkRequests);
    }

    @Override
    protected void onPause() {
        super.onPause();
        root.removeCallbacks(checkRequests);
        CookieManager.getInstance().flush(); // stay logged in when Android ends the app
    }

    @Override
    protected void onDestroy() {
        background.shutdown();
        root.removeCallbacks(checkRequests);
        root.removeView(web);
        web.destroy();
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        web.evaluateJavascript(CLOSE_SHEET, closed -> {
            if ("true".equals(closed)) return;
            if (web.canGoBack()) web.goBack();
            else moveTaskToBack(true);
        });
    }

    private String address() {
        return address(this);
    }

    static String address(Context context) {
        return memory(context).getString(ADDRESS, null);
    }

    static SharedPreferences memory(Context context) {
        return context.getSharedPreferences("MainActivity", MODE_PRIVATE);
    }

    // --- Requests for an account ---------------------------------------------

    /** Turns the notifications on for the manager, and looks again until someone is logged in. */
    private final Runnable checkRequests = this::checkRequests;

    private void checkRequests() {
        String address = address();
        String cookies = address == null ? null : CookieManager.getInstance().getCookie(address);
        if (cookies == null) {
            root.postDelayed(checkRequests, CHECK_AGAIN);
            return;
        }
        background.execute(() -> {
            try {
                JSONObject notices = Server.notices(address, cookies);
                if (notices.getBoolean("manager")) {
                    RequestCheck.show(this, notices.getJSONArray("requests"));
                    runOnUiThread(this::allowNotifications);
                } else {
                    RequestCheck.stop(this);
                }
            } catch (IOException | JSONException e) {
                runOnUiThread(() -> {
                    root.removeCallbacks(checkRequests);
                    if (hasWindowFocus()) root.postDelayed(checkRequests, CHECK_AGAIN);
                });
            }
        });
    }

    private void allowNotifications() {
        RequestCheck.start(this);
        String permission = Manifest.permission.POST_NOTIFICATIONS;
        boolean allowed = checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
        if (allowed || memory(this).getBoolean(ASKED, false)) return;
        memory(this).edit().putBoolean(ASKED, true).apply(); // once; after that it is in Settings
        requestPermissions(new String[] {permission}, 0);
    }

    // --- What to show --------------------------------------------------------

    private void open(Intent intent) {
        String action = intent.getAction();
        if (CHANGE_ADDRESS.equals(action)) {
            showAddress(address());
            return;
        }
        showWebsite();
        List<Uri> photos = photosIn(intent);
        String text = intent.getStringExtra(Intent.EXTRA_TEXT);
        if (!photos.isEmpty()) {
            sendPhotos(photos);
        } else if (Intent.ACTION_SEND.equals(action) && text != null) {
            web.loadUrl(address() + "/share?text=" + Uri.encode(text));
        } else if (ACCOUNTS.equals(action)) {
            web.loadUrl(address() + "/accounts");
        } else if (web.getUrl() == null) {
            web.loadUrl(address() + "/");
        }
    }

    private void showWebsite() {
        root.removeAllViews();
        root.addView(web);
    }

    private void showAddress(String current) {
        EditText field = new EditText(this);
        field.setHint(R.string.address_hint);
        field.setText(current);
        field.setSingleLine();
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        field.setImeOptions(EditorInfo.IME_ACTION_GO);
        field.setBackgroundResource(R.drawable.field);
        field.setTextColor(getColor(R.color.ink));
        field.setPadding(dp(18), dp(16), dp(18), dp(16));
        Button connect = button(R.string.connect);
        connect.setOnClickListener(v -> connect(field, connect));
        field.setOnEditorActionListener((v, id, event) -> connect.performClick());
        showPage(R.string.address_title, R.string.address_help, field, connect);
    }

    private void connect(EditText field, Button button) {
        String typed = field.getText().toString().trim();
        if (!typed.contains("://")) typed = "https://" + typed;
        Uri uri = Uri.parse(typed);
        String host = uri.getHost();
        if (host == null || !"https".equalsIgnoreCase(uri.getScheme())) {
            field.setError(getString(R.string.need_https));
            return;
        }
        String address = "https://" + uri.getAuthority().toLowerCase(Locale.ROOT);
        button.setEnabled(false);
        background.execute(() -> {
            boolean found = Server.isThere(address);
            runOnUiThread(() -> {
                button.setEnabled(true);
                if (!found) {
                    field.setError(getString(R.string.not_found));
                    return;
                }
                memory(this).edit().putString(ADDRESS, address).apply();
                web.clearHistory();
                // What was shared before the address was known still goes through.
                Intent intent = getIntent();
                boolean shared = Intent.ACTION_SEND.equals(intent.getAction())
                        || Intent.ACTION_SEND_MULTIPLE.equals(intent.getAction());
                if (shared) {
                    open(intent);
                } else {
                    showWebsite();
                    web.loadUrl(address + "/");
                }
            });
        });
    }

    private void showOffline() {
        Button retry = button(R.string.retry);
        retry.setOnClickListener(v -> {
            showWebsite();
            web.reload();
        });
        Button change = button(R.string.change_address);
        change.setOnClickListener(v -> showAddress(address()));
        showPage(R.string.offline_title, R.string.offline_help, retry, change);
    }

    private void showPage(int title, int help, View... views) {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setGravity(Gravity.CENTER_VERTICAL);
        page.setPadding(dp(24), dp(24), dp(24), dp(24));
        page.addView(label(title, 28, true));
        page.addView(label(help, 16, false));
        for (View view : views) {
            LinearLayout.LayoutParams size = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            size.topMargin = dp(16);
            page.addView(view, size);
        }
        root.removeAllViews();
        root.addView(page);
    }

    private TextView label(int text, int size, boolean bold) {
        TextView label = new TextView(this);
        label.setText(text);
        label.setTextSize(size);
        label.setTextColor(getColor(R.color.ink));
        label.setPadding(0, 0, 0, dp(8));
        if (bold) label.setTypeface(label.getTypeface(), android.graphics.Typeface.BOLD);
        return label;
    }

    private Button button(int text) {
        Button button = new Button(this);
        button.setText(text);
        button.setAllCaps(false);
        button.setTextSize(16);
        button.setMinHeight(dp(56));
        button.setTextColor(getColor(R.color.on_primary));
        button.setBackgroundResource(R.drawable.button);
        return button;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    /** Keeps the page clear of the status bar, the navigation bar and the keyboard. */
    private void fitBetweenTheBars() {
        getWindow().setDecorFitsSystemWindows(false);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets bars = insets.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return WindowInsets.CONSUMED;
        });
        boolean night = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK)
                == Configuration.UI_MODE_NIGHT_YES;
        int dark = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
        root.post(() -> {
            WindowInsetsController bars = getWindow().getInsetsController();
            if (bars != null) bars.setSystemBarsAppearance(night ? 0 : dark, dark);
        });
    }

    // --- The website ---------------------------------------------------------

    private void setUpWebsite() {
        web.setBackgroundColor(getColor(R.color.background));
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri target = request.getUrl();
                Uri own = Uri.parse(String.valueOf(address()));
                boolean same = String.valueOf(target.getScheme()).equals(own.getScheme())
                        && String.valueOf(target.getAuthority()).equals(own.getAuthority());
                if (same) return false;
                // Other sites open in the browser, never in here.
                String scheme = String.valueOf(target.getScheme());
                if (scheme.equals("https") || scheme.equals("http")) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, target));
                    } catch (ActivityNotFoundException e) {
                        // no browser: nothing to open it with
                    }
                }
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) showOffline();
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                recreate(); // Android took back the memory of the page
                return true;
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(
                    WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (waitingForFile != null) waitingForFile.onReceiveValue(null);
                waitingForFile = callback;
                try {
                    startActivityForResult(chooser(params), CHOOSE_FILE);
                } catch (ActivityNotFoundException e) {
                    waitingForFile = null;
                    return false;
                }
                return true;
            }
        });
    }

    /** Files and photos, with the camera next to them. */
    private Intent chooser(WebChromeClient.FileChooserParams params) {
        Intent files = new Intent(Intent.ACTION_GET_CONTENT);
        files.addCategory(Intent.CATEGORY_OPENABLE);
        String[] types = String.join(",", params.getAcceptTypes()).split(",");
        files.setType(types.length == 1 && !types[0].isEmpty() ? types[0] : "*/*");
        if (types.length > 1) files.putExtra(Intent.EXTRA_MIME_TYPES, types);
        files.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,
                params.getMode() == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE);
        Intent chooser = Intent.createChooser(files, getString(R.string.choose_photo));

        ContentValues photo = new ContentValues();
        photo.put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg");
        photo.put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/Maankeuken");
        try {
            cameraPhoto = getContentResolver()
                    .insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, photo);
        } catch (RuntimeException e) {
            cameraPhoto = null; // storage is full or missing: choosing a file still works
        }
        if (cameraPhoto != null) {
            Intent camera = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
            camera.putExtra(MediaStore.EXTRA_OUTPUT, cameraPhoto);
            camera.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                    | Intent.FLAG_GRANT_READ_URI_PERMISSION);
            camera.setClipData(ClipData.newRawUri("", cameraPhoto));
            chooser.putExtra(Intent.EXTRA_INITIAL_INTENTS, new Intent[] {camera});
        }
        return chooser;
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != CHOOSE_FILE) return;
        List<Uri> chosen = new ArrayList<>();
        if (result == RESULT_OK && data != null) {
            ClipData clip = data.getClipData();
            if (clip != null) {
                for (int i = 0; i < clip.getItemCount(); i++) chosen.add(clip.getItemAt(i).getUri());
            } else if (data.getData() != null) {
                chosen.add(data.getData());
            }
        }
        if (cameraPhoto != null) {
            if (result == RESULT_OK && chosen.isEmpty()) chosen.add(cameraPhoto);
            // The camera was not used, so its empty place in the gallery goes away.
            else if (!chosen.contains(cameraPhoto)) getContentResolver().delete(cameraPhoto, null, null);
            cameraPhoto = null;
        }
        if (waitingForFile != null) {
            waitingForFile.onReceiveValue(chosen.isEmpty() ? null : chosen.toArray(new Uri[0]));
            waitingForFile = null;
        }
    }

    // --- Shared photos -------------------------------------------------------

    private List<Uri> photosIn(Intent intent) {
        List<Uri> found = new ArrayList<>();
        if (Intent.ACTION_SEND.equals(intent.getAction())) {
            Uri photo = intent.getParcelableExtra(Intent.EXTRA_STREAM);
            if (photo != null) found.add(photo);
        } else if (Intent.ACTION_SEND_MULTIPLE.equals(intent.getAction())) {
            List<Uri> photos = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (photos != null) found.addAll(photos);
        }
        // A file path could point another app's request at this app's own files.
        found.removeIf(uri -> uri == null || !ContentResolver.SCHEME_CONTENT.equals(uri.getScheme()));
        return found;
    }

    private void sendPhotos(List<Uri> photos) {
        String address = address();
        String cookies = CookieManager.getInstance().getCookie(address);
        Toast.makeText(this, R.string.sending, Toast.LENGTH_SHORT).show();
        if (web.getUrl() == null) web.loadUrl(address + "/");
        background.execute(() -> {
            try {
                long id = Server.sendPhotos(address, cookies, getContentResolver(), photos);
                runOnUiThread(() -> web.loadUrl(address + "/share?job=" + id));
            } catch (Server.NotLoggedIn e) {
                say(R.string.log_in_first);
            } catch (IOException | JSONException | SecurityException e) {
                Log.w("Maankeuken", "photos not sent", e);
                say(R.string.send_failed);
            }
        });
    }

    private void say(int text) {
        runOnUiThread(() -> Toast.makeText(this, text, Toast.LENGTH_LONG).show());
    }
}
