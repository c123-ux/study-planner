"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.emptyUserModelForm = emptyUserModelForm;
exports.formFromRow = formFromRow;
exports.buildSavePayload = buildSavePayload;
exports.buildTestPayload = buildTestPayload;
exports.resolveKeyState = resolveKeyState;
exports.testBlockReason = testBlockReason;
exports.keyStateText = keyStateText;
exports.testResultTitle = testResultTitle;
exports.usageOf = usageOf;
exports.keyNeedsReentry = keyNeedsReentry;
exports.savedKeyUsable = savedKeyUsable;
exports.isInUse = isInUse;
exports.formFingerprint = formFingerprint;
exports.effectiveTagType = effectiveTagType;
exports.effectiveTitle = effectiveTitle;
exports.effectiveTagLabel = effectiveTagLabel;
exports.saveMessage = saveMessage;
exports.applyVendor = applyVendor;
exports.testMeta = testMeta;
/** 新增配置的初始值：文字字段全空，不预选任何服务商；只有数值参数给中性初值。
   *  is_default 一律 false——新保存的配置默认是「备用」，设为当前使用必须由用户主动勾选。 */
function emptyUserModelForm() {
    return {
        name: '',
        provider: '',
        base_url: '',
        model: '',
        api_key: '',
        clear_api_key: false,
        temperature: 0.3,
        max_tokens: 4096,
        supports_vision: false,
        reasoning_level: 'medium',
        is_active: true,
        is_default: false,
        status: 'enabled',
        note: '',
    };
}
const text = (v) => (typeof v === 'string' ? v.trim() : '');
/** 编辑时用已保存的那行填表；Key 永远不回填，输入框留空表示保留 */
function formFromRow(row) {
    return {
        ...emptyUserModelForm(),
        name: row.name ?? '',
        provider: row.provider ?? '',
        base_url: row.base_url ?? '',
        model: row.model ?? '',
        temperature: row.temperature,
        max_tokens: row.max_tokens,
        supports_vision: row.supports_vision ?? false,
        reasoning_level: row.reasoning_level ?? 'medium',
        is_active: row.is_active,
        is_default: row.is_default,
        status: row.status,
        note: row.note ?? row.remark ?? '',
    };
}
/** 保存请求体：不带 id（id 在 URL 里）；Key 留空且没勾清除时不提交该字段，后端按「保留」处理 */
function buildSavePayload(form, editing) {
    const payload = {
        name: text(form.name),
        provider: text(form.provider) || null,
        base_url: text(form.base_url) || null,
        model: text(form.model),
        temperature: form.temperature,
        max_tokens: form.max_tokens,
        supports_vision: form.supports_vision,
        reasoning_level: form.reasoning_level,
        is_active: form.is_active,
        status: form.status,
        is_default: form.is_default,
        note: form.note ?? null,
    };
    const key = text(form.api_key);
    if (key)
        payload.api_key = key;
    if (editing && form.clear_api_key)
        payload.clear_api_key = true;
    return payload;
}
/** 测试请求体：编辑时带 id → Key 留空就用这条配置已保存的 Key；新增不带 id */
function buildTestPayload(form, editingId) {
    const payload = {
        name: text(form.name),
        provider: text(form.provider) || null,
        model: text(form.model),
        base_url: text(form.base_url) || null,
        temperature: form.temperature,
        max_tokens: form.max_tokens,
        supports_vision: form.supports_vision,
        reasoning_level: form.reasoning_level,
    };
    if (editingId !== null)
        payload.id = editingId;
    const key = text(form.api_key);
    if (key)
        payload.api_key = key;
    return payload;
}
/**
 * 当前这把 Key 会从哪里来：
 * - saved      编辑中，输入框空，沿用已保存的 Key
 * - replaced   输入了新 Key（保存后覆盖）
 * - cleared    勾了「清除已保存的 Key」
 * - unreadable 编辑中，输入框空，但已保存的 Key 解不开（damaged / unsupported），必须重新输入
 * - empty      没有任何 Key 可用
 */
function resolveKeyState(form, savedConfigured, editing, savedState = 'ok') {
    if (editing && form.clear_api_key)
        return 'cleared';
    if (text(form.api_key))
        return 'replaced';
    if (editing && (savedState === 'damaged' || savedState === 'unsupported'))
        return 'unreadable';
    if (editing && savedConfigured)
        return 'saved';
    return 'empty';
}
/** 返回 null 表示可以发测试请求；否则是给用户看的原因（前端直接拦，不发无效请求） */
function testBlockReason(form, keyState) {
    if (!text(form.name))
        return '先填写配置名称';
    if (!text(form.model))
        return '先填写模型名称';
    if (!text(form.base_url))
        return '先填写接口地址';
    if (keyState === 'cleared')
        return '已勾选清除 Key，测试前请先粘贴新的 Key';
    if (keyState === 'unreadable')
        return '已保存的 Key 无法解密，粘贴新的 Key 后才能测试';
    if (keyState === 'empty')
        return '还没有可用的 API Key，请先粘贴';
    return null;
}
/** Key 一栏的状态文案：编辑框留空 + 明确告诉用户留空意味着什么 */
function keyStateText(keyState, masked) {
    switch (keyState) {
        case 'saved':
            return `已保存一把 Key（${masked}）。输入框留空就是继续用它，粘贴新 Key 会覆盖。`;
        case 'replaced':
            return '已输入新的 Key：保存后会覆盖原来的 Key。';
        case 'cleared':
            return '保存后将清除已保存的 Key，这份配置会暂时无法调用模型。';
        case 'unreadable':
            return '已保存的 Key 无法解密（可能更换过 Windows 账户或数据被改动），需要重新输入；不粘贴新 Key 直接保存不会改动它。';
        default:
            return '尚未保存 Key：粘贴后才能调用模型。';
    }
}
function testResultTitle(result) {
    if (result.mode === 'unconfigured')
        return '还不能测试';
    return result.ok ? '测试通过' : '测试失败';
}
const USAGE_LABELS = {
    in_use: '使用中',
    standby: '备用',
    disabled: '已停用',
};
/** 这份配置此刻的角色：以后端给的 usage 为准；接口没给时按两个开关推导，规则与后端一致
 *  （启用 + 设为当前使用 = 使用中；只启用 = 备用；没启用 = 已停用） */
function usageOf(row) {
    const fallback = row.is_active ? (row.is_default ? 'in_use' : 'standby') : 'disabled';
    const usage = (row.usage || fallback);
    return { usage, label: row.usage_label || USAGE_LABELS[usage] };
}
/** 已保存的 Key 解不开（damaged / unsupported）：界面上要标「需要重新输入」 */
function keyNeedsReentry(row) {
    const state = row.api_key?.state;
    return state === 'damaged' || state === 'unsupported';
}
/** 列表行的「测试 / 清除 Key」能不能用已保存的 Key */
function savedKeyUsable(row) {
    if (keyNeedsReentry(row))
        return false;
    return Boolean(row.api_key?.configured);
}
/** 这份配置是不是此刻真正在用的那份（以后端 effective 为准，不按 is_default 猜） */
function isInUse(effective, row) {
    return effective?.source === 'user' && effective.config_id === row.id;
}
/** 表单指纹：测试结果只对「测试那一刻的表单」负责，之后改了任何一项都要重新测试。
 *  Key 只以一个不可逆的小哈希参与，指纹里不出现 Key 本身。 */
function formFingerprint(form, editingId) {
    return [
        editingId === null ? 'new' : String(editingId),
        text(form.name),
        text(form.provider),
        text(form.base_url),
        text(form.model),
        String(Number(form.temperature)),
        String(Number(form.max_tokens)),
        hashText(text(form.api_key)),
        form.clear_api_key ? 'clear' : 'keep',
    ].join('|');
}
function hashText(value) {
    let h = 5381;
    for (let i = 0; i < value.length; i++)
        h = ((h * 33) ^ value.charCodeAt(i)) >>> 0;
    return h.toString(16);
}
/** 来源标签的配色：个人默认（绿）/ 管理员系统默认（琥珀）/ 环境变量或未配置（灰） */
function effectiveTagType(source) {
    if (source === 'user')
        return 'success';
    if (source === 'db')
        return 'warning';
    return 'info';
}
/** 顶部「当前实际使用」的主文案 */
/** 「当前实际使用」标题：配置名 + 完整模型名。来源写在旁边的标签里，标题不重复「正在使用管理员系统默认：」这类前缀 */
function effectiveTitle(effective) {
    if (!effective)
        return '正在读取当前模型…';
    if ((effective.source === 'user' || effective.source === 'db') && effective.name) {
        return `${effective.name} · ${effective.model}`;
    }
    if (effective.source === 'env' && effective.configured) {
        return `环境变量配置 · ${effective.model}`;
    }
    return '尚未配置可用模型';
}
/**
 * 「当前实际使用」标签：写明回退来源（个人默认 / 管理员系统默认 / 环境变量）。
 * 连环境变量里都没有可用 Key 时，来源标签没有意义，直接写「未配置」。
 */
function effectiveTagLabel(effective) {
    if (!effective)
        return '读取中';
    if (effective.source === 'env' && !effective.configured)
        return '未配置';
    return effective.source_label;
}
/** 保存后的提示：说清这份配置保存后是什么角色，以及此刻真正在用的是谁 */
function saveMessage(saved, currentTitle, created) {
    if (created) {
        return saved?.usage === 'in_use'
            ? '已添加，并设为当前使用'
            : `已添加为备用配置（没有设为当前使用）；当前使用的仍是：${currentTitle}`;
    }
    if (saved?.cleared_default)
        return `已保存，并取消了「使用中」；当前使用：${currentTitle}`;
    if (saved?.usage === 'in_use')
        return '已保存；这份配置正在使用中';
    if (saved?.usage === 'standby')
        return '已保存为备用配置（没有设为当前使用）';
    return '已保存；这份配置已停用';
}
/** 用户主动点选服务商快捷入口后，把该厂商的预设填进表单：服务商、接口地址、示例模型名一并带出，
 *  配置名称自动跟随厂商（名称为空或仍是厂商默认名时跟随，用户手动起过名字则保留）。
 *  Key、温度、Token、开关一律不动。不点选厂商、直接手动填时（自定义模型），名称/服务商保持留空由用户自己写。 */
function applyVendor(form, preset, vendorLabels = []) {
    const current = text(form.name);
    const autoNamed = !current || vendorLabels.includes(current);
    return {
        ...form,
        provider: preset.provider || preset.label,
        base_url: preset.base_url,
        model: preset.models[0] ?? '',
        name: autoNamed ? preset.label : form.name,
    };
}
/** 测试结果下方的一行元信息：用的哪个模型、实际请求的端点、耗时。不含 Key。 */
function testMeta(result) {
    const bits = [];
    if (result.model)
        bits.push(`模型 ${result.model}`);
    if (result.endpoint)
        bits.push(`请求 ${result.endpoint}`);
    if (typeof result.latency_ms === 'number')
        bits.push(`耗时 ${(result.latency_ms / 1000).toFixed(1)} 秒`);
    return bits.join(' · ');
}
