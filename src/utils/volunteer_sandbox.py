"""开发人员的双角色体验，仅返回页面；所有模拟交互由浏览器内存承载。"""
import uuid


def sandbox_html():
    def channel(role, contact):
        return (f'<h3>志愿者对话通道</h3><label>调度联系人<select aria-label="{role}模拟调度联系人">'
                f'<option>{contact}</option></select></label><div data-sim-messages="{role}"></div>'
                f'<div data-sim-preview="{role}" class="vol-image-preview"></div>'
                f'<div class="vol-composer" data-sim-composer="{role}">'
                f'<label class="vol-sim-attach" title="添加图片" aria-label="添加图片">+'
                f'<input type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple data-sim-images="{role}" /></label>'
                f'<textarea data-sim-draft="{role}" aria-label="{role}模拟消息" '
                'rows="1" maxlength="2000" placeholder="输入模拟调度消息"></textarea>'
                f'<button type="button" data-sim-voice="{role}" aria-label="语音输入（模拟）" title="模拟语音输入"></button>'
                f'<button type="button" data-sim-send="{role}" aria-label="发送调度消息" title="发送" disabled>↑</button></div>')
    return ('<div id="volunteer-developer-sandbox" data-sandbox-session="' + uuid.uuid4().hex + '">'
            '<p class="vol-sandbox-note">开发人员体验区 · 以下均为虚拟角色和模拟位置。交互仅保留在本页面，刷新或退出后重置，不写入真实账号、签到记录或调度消息。</p>'
            '<div class="vol-sandbox-actions">'
            '<button type="button" data-sim-action="reset">重置模拟体验</button></div>'
            '<div class="vol-sandbox-columns">'
            '<section data-sim-panel="staff" aria-label="景区工作者模拟界面"><h2>景区工作者</h2><article class="vol-status">'
            '<h3>志愿调度工作台</h3><p>当前角色：模拟景区工作人员。可查看模拟志愿者的签到状态并发送工作安排。</p></article>'
            '<div data-sim-duty></div>' + channel('staff', '模拟志愿者')
            + '<div data-sim-staff-history class="vol-attendance"></div></section>'
            '<section data-sim-panel="volunteer" aria-label="志愿者模拟界面"><h2>志愿者</h2><div data-sim-status></div>'
            '<div class="vol-sandbox-actions"><button type="button" data-sim-action="checkin">签到 · 模拟当前位置</button>'
            '<button type="button" data-sim-action="checkout" disabled>签退 · 保存模拟记录</button></div>'
            + channel('volunteer', '模拟景区工作人员') + '<div data-sim-history></div></section></div>'
            '<p data-sim-notice role="status" aria-live="polite"></p></div>')
