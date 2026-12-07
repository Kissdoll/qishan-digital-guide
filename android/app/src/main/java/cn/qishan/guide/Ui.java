package cn.qishan.guide;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.BitmapFactory;
import android.graphics.Typeface;
import android.content.res.ColorStateList;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.LayerDrawable;
import android.graphics.drawable.StateListDrawable;
import android.text.InputType;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import java.util.List;
import java.util.function.IntConsumer;

final class Ui {
    static final int INK = 0xff293451, MUTED = 0xff756d89;
    static final int PURPLE = 0xff7557d5, BACKGROUND = 0xffeef0fc;
    static final int WHITE = Color.WHITE, SECONDARY = 0xfff0f2fd, SECONDARY_INK = 0xff5265aa;
    static final int BORDER = 0xffeee8fa, FIELD = 0xfff7f6fc, FIELD_BORDER = 0xffece7f5;
    final Activity activity;
    Ui(Activity activity) { this.activity = activity; }
    int dp(float value) { return Math.round(value * activity.getResources().getDisplayMetrics().density); }
    GradientDrawable background(int color, int radius) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(color);
        drawable.setCornerRadius(dp(radius));
        return drawable;
    }
    GradientDrawable surface(int color, int radius, int border) {
        GradientDrawable drawable = background(color, radius);
        drawable.setStroke(dp(1), border);
        return drawable;
    }
    GradientDrawable gradient(GradientDrawable.Orientation direction, int radius, int... colors) {
        GradientDrawable drawable = new GradientDrawable(direction, colors);
        drawable.setCornerRadius(dp(radius));
        return drawable;
    }
    Drawable pressable(Drawable fill, int radius) {
        StateListDrawable highlight = new StateListDrawable();
        highlight.addState(new int[]{android.R.attr.state_enabled, android.R.attr.state_pressed},
                background(0x626246cf, radius));
        highlight.addState(new int[]{android.R.attr.state_enabled, android.R.attr.state_focused},
                background(0x296246cf, radius));
        highlight.addState(new int[]{}, background(Color.TRANSPARENT, radius));
        return fill == null ? highlight : new LayerDrawable(new Drawable[]{fill, highlight});
    }
    LinearLayout column() {
        LinearLayout view = new LinearLayout(activity);
        view.setOrientation(LinearLayout.VERTICAL);
        return view;
    }
    LinearLayout row() {
        LinearLayout view = new LinearLayout(activity);
        view.setOrientation(LinearLayout.HORIZONTAL);
        view.setGravity(Gravity.CENTER_VERTICAL);
        return view;
    }
    TextView text(String value, int size, int color) {
        TextView view = new TextView(activity);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setLineSpacing(dp(3), 1);
        view.setPadding(0, dp(5), 0, dp(5));
        return view;
    }
    TextView title(String value) {
        TextView view = text(value, 22, INK);
        view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return view;
    }
    TextView section(String value) {
        TextView view = text(value, 16, 0xff485775);
        view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return view;
    }
    void space(LinearLayout parent, int height) { parent.addView(new View(activity), new LinearLayout.LayoutParams(-1, dp(height))); }
    void divider(LinearLayout parent) {
        View line = new View(activity);
        line.setBackgroundColor(BORDER);
        parent.addView(line, new LinearLayout.LayoutParams(-1, dp(1)));
    }
    ImageView asset(String name) {
        ImageView image = new ImageView(activity);
        image.setScaleType(ImageView.ScaleType.FIT_CENTER);
        try (var stream = activity.getAssets().open(name)) { image.setImageBitmap(BitmapFactory.decodeStream(stream)); }
        catch (java.io.IOException ignored) { }
        image.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        return image;
    }
    View icon(String image, String label, int size, int color, int radius, Runnable action) {
        FrameLayout target = new FrameLayout(activity);
        target.setBackground(pressable(surface(color, radius, color == WHITE ? 0xffe8e2f2 : color), radius));
        target.addView(asset(image), new FrameLayout.LayoutParams(dp(size), dp(size), Gravity.CENTER));
        target.setContentDescription(label);
        target.setFocusable(true);
        target.setOnClickListener(v -> action.run());
        return target;
    }
    LinearLayout card(LinearLayout parent) {
        LinearLayout card = column();
        card.setPadding(dp(16), dp(12), dp(16), dp(12));
        card.setBackground(surface(WHITE, 14, BORDER));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.bottomMargin = dp(12);
        parent.addView(card, params);
        return card;
    }
    Button button(String label, Runnable action) {
        Button view = new Button(activity);
        view.setText(label);
        view.setTextSize(14);
        view.setAllCaps(false);
        view.setTextColor(SECONDARY_INK);
        view.setMinHeight(dp(42));
        view.setMinimumHeight(dp(42));
        view.setMinimumWidth(0);
        view.setMinWidth(0);
        view.setPadding(dp(12), dp(6), dp(12), dp(6));
        view.setStateListAnimator(null);
        view.setBackground(pressable(background(SECONDARY, 9), 9));
        view.setOnClickListener(v -> action.run());
        return view;
    }
    Button primary(String label, Runnable action) {
        Button view = button(label, action);
        view.setTextColor(WHITE);
        view.setBackground(pressable(gradient(GradientDrawable.Orientation.LEFT_RIGHT, 9, 0xff8a70e7, 0xff536fed), 9));
        return view;
    }
    Button link(String label, Runnable action) {
        Button view = button(label, action);
        view.setTextColor(PURPLE);
        view.setBackground(pressable(null, 8));
        view.setGravity(Gravity.CENTER_VERTICAL | Gravity.START);
        return view;
    }
    void menuItem(LinearLayout parent, String label, Runnable action) {
        LinearLayout item = row();
        item.setMinimumHeight(dp(49));
        item.setPadding(dp(3), 0, dp(3), 0);
        item.setBackground(pressable(null, 8));
        item.addView(text(label, 15, 0xff5e5075), new LinearLayout.LayoutParams(0, -2, 1));
        item.addView(text("›", 22, 0xffa49bb9));
        item.setOnClickListener(v -> action.run());
        item.setContentDescription(label);
        item.setFocusable(true);
        parent.addView(item, new LinearLayout.LayoutParams(-1, -2));
        divider(parent);
    }
    void button(LinearLayout parent, String label, Runnable action) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.topMargin = dp(6);
        parent.addView(button(label, action), params);
    }
    EditText field(LinearLayout parent, String label, boolean password, int lines) {
        parent.addView(text(label, 13, MUTED));
        EditText input = new EditText(activity);
        input.setTextSize(16);
        input.setTextColor(INK);
        input.setSingleLine(lines == 1);
        input.setMinLines(lines);
        input.setGravity(Gravity.TOP | Gravity.START);
        input.setPadding(dp(12), dp(12), dp(12), dp(12));
        input.setBackground(surface(FIELD, 8, FIELD_BORDER));
        if (password) input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        else if (lines > 1) input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.bottomMargin = dp(8);
        parent.addView(input, params);
        return input;
    }
    Spinner spinner(LinearLayout parent, String label, List<String> labels, int selected, IntConsumer changed) {
        if (!label.isEmpty()) parent.addView(text(label, 13, MUTED));
        Spinner spinner = new Spinner(activity);
        ArrayAdapter<String> adapter = new ArrayAdapter<>(activity, android.R.layout.simple_spinner_item, labels) {
            @Override public View getView(int position, View recycled, android.view.ViewGroup parent) {
                TextView value = text(getItem(position) + "  ▾", 14, 0xff56617c);
                value.setSingleLine(); value.setEllipsize(TextUtils.TruncateAt.END);
                return value;
            }
        };
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        spinner.setAdapter(adapter);
        spinner.setSelection(Math.max(0, selected), false);
        spinner.setBackground(pressable(surface(FIELD, 8, FIELD_BORDER), 8));
        spinner.setPadding(dp(12), 0, dp(12), 0);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, dp(46));
        params.bottomMargin = dp(8);
        parent.addView(spinner, params);
        spinner.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            boolean first = true;
            @Override public void onItemSelected(AdapterView<?> p, View v, int position, long id) {
                if (first) { first = false; return; }
                changed.accept(position);
            }
            @Override public void onNothingSelected(AdapterView<?> p) { }
        });
        return spinner;
    }
    RatingBar rating(LinearLayout parent) {
        parent.addView(text("点击星星评分，支持半星", 13, MUTED));
        RatingBar rating = new RatingBar(activity, null, android.R.attr.ratingBarStyle);
        rating.setNumStars(5);
        rating.setStepSize(.5f);
        rating.setRating(0);
        rating.setProgressTintList(ColorStateList.valueOf(0xffe2a249));
        parent.addView(rating, new LinearLayout.LayoutParams(-2, -2));
        return rating;
    }
    void pair(LinearLayout row, View view) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, -2, 1);
        if (row.getChildCount() != 0) params.setMarginStart(dp(6));
        row.addView(view, params);
    }
}
