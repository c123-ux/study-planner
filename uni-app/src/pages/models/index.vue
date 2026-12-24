<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import { ref } from 'vue'
import { onPullDownRefresh, onShow } from '@dcloudio/uni-app'
import { api, type UserModel } from '../../utils/api'
import AiLoading from '../../components/AiLoading.vue'
const { themeClass } = useThemePage()

const loading = ref(false)
const models = ref<UserModel[]>([])
const showCreate = ref(false)
const saving = ref(false)

/** 报错弹窗：显示错误类型 + HTTP 状态码 + 后端返回的完整报错信息 */
function showError(title: string, e: any) {
  const status = e?.status
  const kind = status === 401 ? '登录失效' : status === 403 ? '无权限' : status === 422 ? '参数校验失败'
    : status === 400 ? '请求参数错误' : status >= 500 ? '服务端错误'
    : status ? '请求失败' : '网络错误'
  const detail = e?.message || e?.detail || String(e || '未知错误')
  const full = title + '（' + kind + (status ? ' ' + status : '') + '）\n' + detail
  uni.showModal({
    title: title + '（' + kind + (status ? ' ' + status : '') + '）',
    content: detail,
    confirmText: '复制报错',
    cancelText: '关闭',
    confirmColor: 'var(--accent)',
    success: (r) => {
      if (!r.confirm) return
      uni.setClipboardData({
        data: full,
        success: () => uni.showToast({ title: '报错已复制', icon: 'success' }),
        fail: () => uni.showToast({ title: '复制失败', icon: 'none' }),
      })
    },
  })
}
const form = ref({
  name: '', provider: '', model: '', base_url: '',
  api_key: '', temperature: 0.3, max_tokens: 65536, context_length: 262144,
  supports_vision: true, reasoning_level: 'medium', remark: '',
})

async function load() {
  loading.value = true
  try {
    const all = await api.myModels()
    // demo 演示模型一律不展示，只保留真实模型配置
    models.value = (all || []).filter((m) => !/demo|示例|测试模型/i.test(String(m.name || '') + ' ' + String(m.model || '')))
  } catch (e: any) { showError('读取模型配置失败', e) }
  finally { loading.value = false }
}
async function add() {
  if (!form.value.name.trim() || !form.value.model.trim() || !form.value.base_url.trim() || !form.value.api_key.trim()) {
    uni.showToast({ title: '请填全配置名称、模型名、接口地址和 API Key', icon: 'none' })
    return
  }
  saving.value = true
  try {
    await api.createMyModel({
      ...form.value,
      name: form.value.name.trim(),
      model: form.value.model.trim(),
      base_url: form.value.base_url.trim(),
      api_key: form.value.api_key.trim(),
    })
    showCreate.value = false
    form.value = { name: '', provider: '', model: '', base_url: '', api_key: '', temperature: 0.3, max_tokens: 65536, context_length: 262144, supports_vision: true, reasoning_level: 'medium', remark: '' }
    uni.showToast({ title: '已保存', icon: 'success' })
    load()
  } catch (e: any) { showError('保存模型配置失败', e) }
  finally { saving.value = false }
}
async function setDefault(id: number) {
  try {
    await api.setMyModelDefault(id)
    uni.showToast({ title: '已设为使用中', icon: 'success' })
    load()
  } catch (e: any) { showError('设置默认模型失败', e) }
}
function remove(m: UserModel) {
  uni.showModal({
    title: '删除模型',
    content: '确定删除「' + m.name + '」？',
    confirmColor: 'var(--danger)',
    success: async (r) => {
      if (!r.confirm) return
      try { await api.deleteMyModel(m.id); load() }
      catch (e: any) { showError('删除模型配置失败', e) }
    },
  })
}

onShow(load)
onPullDownRefresh(async () => { await load(); uni.stopPullDownRefresh() })
</script>

<template>
  <view class="page" :class="themeClass">
    <view class="head"><text>AI模型配置</text><text class="add" @click="showCreate = true">+ 新增配置</text></view>

    <view v-if="loading" class="card"><AiLoading :detail="'正在读取模型配置'" compact /></view>
    <view v-else-if="!models.length" class="card empty">还没有个人模型配置，点右上角新增，填入服务商接口地址和 API Key 即可使用。</view>

    <view v-for="m in models" :key="m.id" class="card">
      <view class="top">
        <text class="name">{{ m.name }}</text>
        <text v-if="m.is_default" class="badge">使用中</text>
      </view>
      <view class="meta">{{ m.provider }} · {{ m.model }}</view>
      <view class="meta">{{ m.base_url }}</view>
      <view class="meta">Key：{{ m.api_key_masked || '未配置' }} · 最大输出 {{ m.max_tokens }} · 上下文 {{ m.context_length }} · 图片输入{{ m.supports_vision ? '支持' : '不支持' }}</view>
      <view class="ops">
        <text v-if="!m.is_default" class="link" @click="setDefault(m.id)">设为使用中</text>
        <text class="link danger" @click="remove(m)">删除</text>
      </view>
    </view>

    <view v-if="showCreate" class="mask" @click="showCreate = false">
      <view class="sheet" @click.stop>
        <view class="sheet-head"><text>新增个人模型</text><text class="close" @click="showCreate = false">关闭</text></view>
        <input v-model="form.name" class="input" placeholder="配置名称" placeholder-class="ph" />
        <input v-model="form.provider" class="input" placeholder="服务商" placeholder-class="ph" />
        <input v-model="form.base_url" class="input" placeholder="接口地址（API Base）" placeholder-class="ph" />
        <input v-model="form.model" class="input" placeholder="模型名" placeholder-class="ph" />
        <input v-model="form.api_key" class="input" password placeholder="API Key" placeholder-class="ph" />
        <view class="row"><text>最大输出 Token</text><input v-model.number="form.max_tokens" type="number" class="num" /></view>
        <view class="row"><text>上下文长度</text><input v-model.number="form.context_length" type="number" class="num" /></view>
        <view class="row"><text>支持图片输入</text><switch :checked="form.supports_vision" color="var(--accent)" @change="(e:any) => form.supports_vision = e.detail.value" /></view>
        <view class="row"><text>推理等级</text><picker :range="['low','medium','high']" :value="['low','medium','high'].indexOf(form.reasoning_level)" @change="(e:any) => form.reasoning_level = ['low','medium','high'][Number(e.detail.value)]"><text class="pick">{{ form.reasoning_level }}</text></picker></view>
        <input v-model="form.remark" class="input" placeholder="备注（可选）" placeholder-class="ph" />
        <button class="btn" :disabled="saving" @click="add">{{ saving ? '保存中…' : '保存' }}</button>
      </view>
    </view>
  </view>
</template>

<style scoped>
.page { min-height: 100vh; padding: 24rpx 24rpx 60rpx; }
.head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20rpx; font-size: 32rpx; font-weight: 700; color: var(--ink); }
.add { font-size: 24rpx; color: var(--accent); }
.card { background: var(--paper); border: 1rpx solid var(--line); border-radius: 22rpx; padding: 24rpx; margin-bottom: 18rpx; }
.empty { font-size: 23rpx; color: var(--t3); line-height: 1.6; }
.top { display: flex; align-items: center; gap: 12rpx; }
.name { font-size: 28rpx; font-weight: 700; color: var(--ink); }
.badge { font-size: 19rpx; background: var(--done-wash); color: var(--dot-done); padding: 2rpx 10rpx; border-radius: 8rpx; }
.meta { margin-top: 8rpx; font-size: 21rpx; color: var(--t3); word-break: break-all; }
.ops { display: flex; gap: 28rpx; margin-top: 14rpx; padding-top: 12rpx; border-top: 1rpx solid var(--line-faint); }
.link { font-size: 23rpx; color: var(--accent); }
.link.danger { color: var(--danger); }
.mask { position: fixed; left: 0; right: 0; top: 0; bottom: 0; background: rgba(61,52,40,0.45); display: flex; align-items: flex-end; z-index: 100; }
.sheet { width: 100%; max-height: 90vh; overflow-y: auto; background: var(--paper); border-radius: 28rpx 28rpx 0 0; padding: 32rpx 30rpx 50rpx; }
.sheet-head { display: flex; justify-content: space-between; font-size: 30rpx; font-weight: 700; color: var(--ink); margin-bottom: 20rpx; }
.close { font-size: 24rpx; font-weight: 400; color: var(--accent); }
.input { width: 100%; height: 74rpx; padding: 0 20rpx; margin-bottom: 14rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 12rpx; font-size: 25rpx; }
.ph { color: var(--placeholder); }
.row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14rpx; font-size: 23rpx; color: var(--t2); }
.num { width: 160rpx; height: 62rpx; padding: 0 14rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 10rpx; }
.pick { color: var(--accent); }
.btn { margin-top: 10rpx; width: 100%; height: 80rpx; line-height: 80rpx; background: var(--accent); color: var(--paper); border-radius: 14rpx; font-size: 27rpx; }
</style>
