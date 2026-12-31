package io.github.karst.maankeuken;

import android.content.ContentResolver;
import android.net.Uri;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.UUID;
import org.json.JSONException;
import org.json.JSONObject;

/** The few things the app asks the server itself. The rest is done by the website. */
final class Server {
    static final class NotLoggedIn extends IOException {}

    private static final int MAX_PHOTOS = 6;

    /** Whether there is a Maankeuken at this address. */
    static boolean isThere(String address) {
        try {
            HttpURLConnection connection = open(address + "/api/auth/status");
            return connection.getResponseCode() == 200
                    && new JSONObject(read(connection)).has("is_set_up");
        } catch (IOException | JSONException e) {
            return false;
        }
    }

    /** Who asked for an account. "manager" in the answer says whether this is for you to decide. */
    static JSONObject notices(String address, String cookies) throws IOException, JSONException {
        HttpURLConnection connection = open(address + "/api/notices");
        connection.setRequestProperty("Cookie", cookies == null ? "" : cookies);
        int status = connection.getResponseCode();
        if (status == 401) throw new NotLoggedIn();
        if (status != 200) throw new IOException("status " + status);
        return new JSONObject(read(connection));
    }

    /** Sends photos of one recipe, and returns the number of the import. */
    static long sendPhotos(String address, String cookies, ContentResolver files, List<Uri> photos)
            throws IOException, JSONException {
        String boundary = UUID.randomUUID().toString();
        ByteArrayOutputStream body = new ByteArrayOutputStream();
        for (Uri photo : photos.subList(0, Math.min(photos.size(), MAX_PHOTOS))) {
            body.write(text("--" + boundary + "\r\nContent-Disposition: form-data; name=\"files\"; "
                    + "filename=\"photo\"\r\nContent-Type: application/octet-stream\r\n\r\n"));
            try (InputStream in = files.openInputStream(photo)) {
                if (in == null) throw new IOException("no file");
                in.transferTo(body);
            }
            body.write(text("\r\n"));
        }
        body.write(text("--" + boundary + "--\r\n"));

        HttpURLConnection connection = open(address + "/api/imports/photos");
        connection.setRequestProperty("Cookie", cookies == null ? "" : cookies);
        connection.setRequestProperty("Content-Type", "multipart/form-data; boundary=" + boundary);
        connection.setDoOutput(true);
        connection.setFixedLengthStreamingMode(body.size());
        try (OutputStream out = connection.getOutputStream()) {
            body.writeTo(out);
        }
        int status = connection.getResponseCode();
        if (status == 401) throw new NotLoggedIn();
        if (status != 202) throw new IOException("status " + status);
        return new JSONObject(read(connection)).getLong("id");
    }

    private static HttpURLConnection open(String url) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(url).openConnection();
        connection.setConnectTimeout(15_000);
        connection.setReadTimeout(60_000);
        return connection;
    }

    private static String read(HttpURLConnection connection) throws IOException {
        try (InputStream in = connection.getInputStream()) {
            return new String(in.readNBytes(100_000), StandardCharsets.UTF_8);
        }
    }

    private static byte[] text(String value) {
        return value.getBytes(StandardCharsets.UTF_8);
    }

    private Server() {}
}
