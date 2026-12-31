package io.github.karst.maankeuken;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.service.notification.StatusBarNotification;
import android.util.Log;
import android.webkit.CookieManager;
import java.io.IOException;
import java.util.HashSet;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * Asks the server about every fifteen minutes whether someone wants an account, on the phone of the
 * manager only. Android decides on the exact moment, and waits longer while the phone lies still.
 */
public class RequestCheck extends JobService {
    private static final int JOB = 1;
    private static final long EVERY = 15 * 60 * 1000;
    private static final String CHANNEL = "requests";
    private static final String SHOWN = "shown_requests";

    static void start(Context context) {
        JobScheduler jobs = context.getSystemService(JobScheduler.class);
        if (jobs.getPendingJob(JOB) != null) return;
        jobs.schedule(new JobInfo.Builder(JOB, new ComponentName(context, RequestCheck.class))
                .setPeriodic(EVERY)
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true)
                .build());
    }

    static void stop(Context context) {
        context.getSystemService(JobScheduler.class).cancel(JOB);
    }

    @Override
    public boolean onStartJob(JobParameters job) {
        String address = MainActivity.address(this);
        if (address == null) return false;
        String cookies = CookieManager.getInstance().getCookie(address);
        new Thread(() -> {
            try {
                JSONObject notices = Server.notices(address, cookies);
                if (notices.getBoolean("manager")) show(this, notices.getJSONArray("requests"));
                else stop(this);
            } catch (IOException | JSONException e) {
                Log.i("Maankeuken", "no answer about requests: " + e);
            }
            jobFinished(job, false);
        }).start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters job) {
        return false; // the next one comes by itself
    }

    /** One notification for each request, once. It goes away when the request is dealt with. */
    static synchronized void show(Context context, JSONArray requests) throws JSONException {
        NotificationManager notifications = context.getSystemService(NotificationManager.class);
        notifications.createNotificationChannel(new NotificationChannel(
                CHANNEL, context.getString(R.string.requests), NotificationManager.IMPORTANCE_HIGH));
        if (!notifications.areNotificationsEnabled()) return; // shown once they are allowed

        SharedPreferences memory = MainActivity.memory(context);
        Set<String> before = memory.getStringSet(SHOWN, Set.of());
        Set<String> waiting = new HashSet<>();
        for (int i = 0; i < requests.length(); i++) {
            JSONObject request = requests.getJSONObject(i);
            String id = request.getString("id");
            waiting.add(id);
            if (before.contains(id)) continue;
            Intent open = new Intent(context, MainActivity.class).setAction(MainActivity.ACCOUNTS);
            notifications.notify(CHANNEL, Integer.parseInt(id), new Notification.Builder(context, CHANNEL)
                    .setSmallIcon(R.drawable.moon)
                    .setColor(context.getColor(R.color.icon))
                    .setContentTitle(context.getString(R.string.wants_account, request.getString("name")))
                    .setContentText(context.getString(R.string.tap_to_decide))
                    .setContentIntent(PendingIntent.getActivity(
                            context, 0, open, PendingIntent.FLAG_IMMUTABLE))
                    .setAutoCancel(true)
                    .build());
        }
        for (StatusBarNotification shown : notifications.getActiveNotifications()) {
            if (CHANNEL.equals(shown.getTag()) && !waiting.contains(String.valueOf(shown.getId()))) {
                notifications.cancel(CHANNEL, shown.getId());
            }
        }
        memory.edit().putStringSet(SHOWN, waiting).apply();
    }
}
