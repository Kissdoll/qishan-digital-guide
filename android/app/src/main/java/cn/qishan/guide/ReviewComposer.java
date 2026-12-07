package cn.qishan.guide;

import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.Rect;
import android.text.Editable;
import android.text.InputFilter;
import android.view.Gravity;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.*;

/** Native composer for the public review form. */
final class ReviewComposer {
    final EditText input;
    final RatingBar rating;
    private final Ui ui;
    private final LinearLayout tools, attachment;
    private final ImageButton photo, emoji, mic;
    private final ImageView preview;
    private final Button send;
    private final HorizontalScrollView emojiStrip;
    private boolean keyboardVisible, emojiOpen, recording, busy, hasPhoto;

    ReviewComposer(MainActivity activity, LinearLayout parent, Runnable pickPhoto, Runnable recordVoice,
                   Runnable publish, Runnable removePhoto) {
        ui = activity.ui;
        LinearLayout form = ui.card(parent);
        form.addView(ui.section("分享我的体验"));
        rating = ui.rating(form);
        rating.setPivotX(0f);
        rating.setScaleX(.7f);
        rating.setScaleY(.7f);
        input = ui.field(form, "评价内容", false, 2);
        input.setMaxLines(4);
        input.setHint("写下您的游览体验");
        input.setContentDescription("评价内容");
        input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(500)});
        input.setImeOptions(EditorInfo.IME_FLAG_NO_EXTRACT_UI);
        input.addTextChangedListener(new android.text.TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) { }
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) { refreshButtons(); }
            @Override public void afterTextChanged(Editable s) { }
        });
        rating.setOnRatingBarChangeListener((view, score, fromUser) -> refreshButtons());

        attachment = ui.row();
        preview = new ImageView(activity);
        preview.setScaleType(ImageView.ScaleType.CENTER_CROP);
        preview.setBackground(ui.background(Ui.SECONDARY, 8));
        preview.setClipToOutline(true);
        preview.setContentDescription("评价配图预览");
        attachment.addView(preview, new LinearLayout.LayoutParams(ui.dp(54), ui.dp(54)));
        attachment.addView(ui.link("移除配图", removePhoto));
        form.addView(attachment);

        tools = ui.row();
        photo = tool(activity, R.drawable.ic_composer_image, "评价上传图片", pickPhoto);
        emoji = tool(activity, R.drawable.ic_composer_emoji, "评价表情", this::toggleEmoji);
        mic = tool(activity, R.drawable.ic_composer_microphone, "评价语音输入", recordVoice);
        tools.addView(photo);
        tools.addView(emoji);
        tools.addView(mic);
        tools.addView(new Space(activity), new LinearLayout.LayoutParams(0, 1, 1));
        send = ui.primary("发送", publish);
        send.setContentDescription("发送评价");
        tools.addView(send, new LinearLayout.LayoutParams(ui.dp(66), ui.dp(40)));
        form.addView(tools);

        emojiStrip = new HorizontalScrollView(activity);
        emojiStrip.setHorizontalScrollBarEnabled(false);
        LinearLayout choices = ui.row();
        String[][] common = {{"😊", "微笑"}, {"😂", "笑哭"}, {"😍", "喜欢"}, {"😮", "惊讶"},
                {"🙏", "合十"}, {"👍", "点赞"}, {"📸", "相机"}, {"❤️", "红心"}};
        for (String[] choice : common) {
            Button option = ui.link(choice[0], () -> insertText(choice[0]));
            option.setContentDescription(choice[1]);
            option.setTextSize(21);
            option.setGravity(Gravity.CENTER);
            option.setPadding(0, 0, 0, 0);
            choices.addView(option, new LinearLayout.LayoutParams(ui.dp(43), ui.dp(42)));
        }
        emojiStrip.addView(choices);
        form.addView(emojiStrip);
        form.addView(ui.text("评价通过审核后公开", 12, Ui.MUTED));
        update(false, false, false, null);
    }

    private ImageButton tool(MainActivity activity, int icon, String label, Runnable action) {
        ImageButton button = new ImageButton(activity);
        button.setImageResource(icon);
        button.setScaleType(ImageView.ScaleType.FIT_CENTER);
        button.setImageTintList(ColorStateList.valueOf(Ui.MUTED));
        button.setPadding(ui.dp(11), ui.dp(11), ui.dp(11), ui.dp(11));
        button.setLayoutParams(new LinearLayout.LayoutParams(ui.dp(44), ui.dp(44)));
        button.setBackground(ui.pressable(null, 8));
        button.setContentDescription(label);
        button.setOnClickListener(view -> action.run());
        return button;
    }

    void update(boolean keyboard, boolean recording, boolean busy, Bitmap photoPreview) {
        boolean revealed = keyboard && !keyboardVisible;
        keyboardVisible = keyboard;
        this.recording = recording;
        this.busy = busy;
        hasPhoto = photoPreview != null;
        if (!keyboard) emojiOpen = false;
        preview.setImageBitmap(photoPreview);
        attachment.setVisibility(hasPhoto ? View.VISIBLE : View.GONE);
        tools.setVisibility(keyboard || recording ? View.VISIBLE : View.GONE);
        photo.setVisibility(keyboard ? View.VISIBLE : View.GONE);
        emoji.setVisibility(keyboard ? View.VISIBLE : View.GONE);
        send.setVisibility(keyboard ? View.VISIBLE : View.GONE);
        mic.setImageResource(recording ? R.drawable.ic_composer_stop : R.drawable.ic_composer_microphone);
        mic.setContentDescription(recording ? "结束评价录音" : "评价语音输入");
        mic.setImageTintList(ColorStateList.valueOf(recording ? 0xffa64b5a : Ui.MUTED));
        input.setHint(recording ? "正在录音 · 点击停止图标" : "写下您的游览体验");
        refreshButtons();
        if (revealed) revealTools();
    }

    private void refreshButtons() {
        if (send == null) return;
        boolean editing = !recording && !busy;
        photo.setEnabled(editing);
        emoji.setEnabled(editing);
        mic.setEnabled(!busy);
        emoji.setImageTintList(ColorStateList.valueOf(emojiOpen ? Ui.PURPLE : Ui.MUTED));
        emojiStrip.setVisibility(keyboardVisible && emojiOpen && editing ? View.VISIBLE : View.GONE);
        boolean canSend = editing && rating.getRating() > 0 && !input.getText().toString().trim().isEmpty();
        send.setEnabled(canSend);
        send.setAlpha(canSend ? 1f : .45f);
    }

    private void toggleEmoji() {
        emojiOpen = !emojiOpen;
        refreshButtons();
        if (emojiOpen) revealTools();
    }

    private void revealTools() {
        View last = emojiOpen ? emojiStrip : tools;
        last.post(() -> {
            if (last.isShown()) last.requestRectangleOnScreen(new Rect(0, 0, last.getWidth(), last.getHeight()), true);
        });
    }

    void insertText(String value) {
        Editable text = input.getText();
        int anchor = input.getSelectionStart(), focus = input.getSelectionEnd();
        int start = anchor < 0 || focus < 0 ? text.length() : Math.min(anchor, focus);
        int end = anchor < 0 || focus < 0 ? text.length() : Math.max(anchor, focus);
        int untouched = text.length() - (end - start);
        text.replace(start, end, value);
        input.setSelection(start + text.length() - untouched);
    }
}
