<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { adminApi, userModelApi } from '../api'
import { useAuthStore } from '../stores/auth'
import VendorPicker from '../components/VendorPicker.vue'
import {
  applyVendor,
  emptyUserModelForm,
  formFingerprint,
  testMeta,
  testResultTitle,
} from '../components/userModelForm'
import type {
  AIModelConfigIn,
  AIModelConfigOut,
  EffectiveModel,
  RowStatus,
  UserModelTestResult,
  VendorPreset,
} from '../api/types'

interface AdminForm {
  name: string
  provider: string
  base_url: string
  model: string
  api_key: string
  clear_api_key: boolean
  max_tokens: number
  context_length: number
  supports_vision: boolean
  reasoning_level: 'low' | 'medium' | 'high'
  is_active: boolean
  is_default: boolean
  status: RowStatus
  note: string
  remark: string
}
const blankForm = (): AdminForm => ({
  ...emptyUserModelForm(),
  context_length: 32768,
  remark: '',
})

const REASONING_LABELS: Record<string, string> = { low: '低', medium: '中', high: '高' }
function reasoningLabel(v?: string | null): string {
  return REASONING_LABELS[v || 'medium'] || '中'
}

const loading = ref(true)
const auth = useAuthStore()
const rows = ref<AIModelConfigOut[]>([])
const presets = ref<VendorPreset[]>([])
const effective = ref<EffectiveModel | null>(null)
const testing = ref(0)

const dialogVisible = ref(false)
const submitting = ref(false)
const editingId = ref<number | null>(null)
const formRef = ref<FormInstance>()
const draft = ref<AdminForm>(blankForm())
function setField<K extends keyof AdminForm>(key: K, value: AdminForm[K]) {
  ;(draft.value as any)[key] = value
}
const testResult = ref<UserModelTestResult | null>(null)
const testedFingerprint = ref('')
const testingDraft = ref(false)
const settingDefault = ref(0)

/** 真正正在生效的默认：普通用户看自己的 is_default，管理员看系统的 is_system_default */
function isCurrentDefault(row: AIModelConfigOut) {
  if (auth.isAdmin) return Boolean(row.is_system_default)
  return Boolean(row.is_default) && row.status === 'enabled'
}
// 模板里只用 auth.isAdmin 会被 vue-tsc 当成 Store ref 报错，这里统一成普通值
const useDefaultLabel = computed(() => (auth.isAdmin ? '设为系统默认' : '设为当前使用'))
const adminHint = computed(() =>
  auth.isAdmin
    ? '同一时间只有一个系统默认；设为默认会同时启用，停用默认配置会取消默认'
    : '勾选后你的 AI 调用优先用这条配置；同一时间只有一条',
)

const rules: FormRules = {
  name: [{ required: true, message: '请填配置名称', trigger: 'blur' }],
  base_url: [{ required: true, message: '请填接口地址', trigger: 'blur' }],
  model: [{ required: true, message: '请填模型名', trigger: 'blur' }],
}

const testStale = computed(
  () => testResult.value !== null && testedFingerprint.value !== formFingerprint(draft.value as any, editingId.value),
)
const draftKeyMissing = computed(
  () => !draft.value.api_key?.trim() && editingId.value === null,
)

async function load() {
  loading.value = true
  try {
    const [list, vendors] = await Promise.all([
      auth.isAdmin ? adminApi.listModels() : userModelApi.list(),
      userModelApi.vendors().catch(() => []),
    ])
    rows.value = list as AIModelConfigOut[]
    presets.value = vendors
    // 管理员页也显示真实生效来源，让「为什么我的没生效」一眼可见
    effective.value = await userModelApi.effective().catch(() => null)
  } catch {
    rows.value = []
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  Object.assign(draft.value, blankForm())
  testResult.value = null
  testedFingerprint.value = ''
  dialogVisible.value = true
}

function openEdit(row: AIModelConfigOut) {
  editingId.value = row.id
  Object.assign(draft.value, {
    ...blankForm(),
    name: row.name,
    provider: row.provider ?? '',
    model: row.model,
    base_url: row.base_url ?? '',
    max_tokens: row.max_tokens,
    context_length: row.context_length ?? 32768,
    supports_vision: row.supports_vision ?? false,
    reasoning_level: row.reasoning_level ?? 'medium',
    is_default: row.is_default,
    is_active: row.status === 'enabled',
    status: row.status,
    remark: row.remark ?? '',
  })
  testResult.value = null
  testedFingerprint.value = ''
  dialogVisible.value = true
}

function chooseVendor(preset: VendorPreset) {
  Object.assign(
    draft.value,
    applyVendor(
      draft.value as any,
      preset,
      presets.value.map((p) => p.label),
    ),
  )
  testResult.value = null
  testedFingerprint.value = ''
}

function savePayload(): AIModelConfigIn {
  return {
    name: draft.value.name.trim(),
    provider: draft.value.provider?.trim() || null,
    model: draft.value.model.trim(),
    base_url: draft.value.base_url?.trim() || null,
    api_key: draft.value.api_key?.trim() || null,
    max_tokens: Number(draft.value.max_tokens),
    context_length: Number(draft.value.context_length) || 32768,
    supports_vision: draft.value.supports_vision,
    reasoning_level: draft.value.reasoning_level,
    status: draft.value.status,
    is_default: Boolean(draft.value.is_default),
    remark: draft.value.remark?.trim() || null,
  }
}

async function submit() {
  if (!formRef.value) return
  if (!(await formRef.value.validate().catch(() => false))) return
  submitting.value = true
  try {
    const created = editingId.value === null
    if (auth.isAdmin) {
      // 管理员：维护系统级配置
      const saved = created
        ? await adminApi.createModel(savePayload())
        : await adminApi.updateModel(editingId.value!, savePayload())
      dialogVisible.value = false
      if (saved.is_system_default) ElMessage.success('已设为管理员系统默认，AI 调用立即生效')
      else if (saved.status === 'enabled') ElMessage.info('已保存；这份配置没有设为系统默认，不会生效')
      else ElMessage.success('已保存；这份配置已停用')
    } else {
      // 普通用户：维护自己的个人配置（后端按 Token 隔离）
      const payload = savePayload()
      if (created) {
        await userModelApi.create({
          ...payload,
          is_default: draft.value.is_default,
          is_active: draft.value.status === 'enabled',
        })
      } else {
        await userModelApi.update(editingId.value!, payload)
      }
      dialogVisible.value = false
      ElMessage.success('已保存到我的模型配置')
    }
    await load()
  } catch {
    /* 拦截器已提示 */
  } finally {
    submitting.value = false
  }
}

/** 弹窗里测试：新增用表单 Key；编辑留空则沿用这条配置已保存的 Key */
async function testDraft() {
  const fingerprint = formFingerprint(draft.value as any, editingId.value)
  testingDraft.value = true
  testResult.value = null
  try {
    // 按角色分流：管理员测系统配置，普通用户测自己的配置。
    // 原来不分流，普通用户永远打到管理员接口，被 require_admin 挡回 404「页面不存在」。
    const payload = { ...savePayload(), id: editingId.value ?? undefined }
    testResult.value = auth.isAdmin
      ? await adminApi.testModel(payload)
      : await userModelApi.test(payload)
    testedFingerprint.value = fingerprint
  } catch {
    /* 拦截器已提示 */
  } finally {
    testingDraft.value = false
  }
}

/** 列表行上的「测试」：只用这条配置已保存的 Key */
async function testRow(row: AIModelConfigOut) {
  testing.value = row.id
  try {
    const payload = {
      id: row.id,
      name: row.name,
      provider: row.provider,
      model: row.model,
      base_url: row.base_url,
      max_tokens: row.max_tokens,
      context_length: row.context_length,
      status: row.status,
      is_default: row.is_default,
      remark: row.remark,
    }
    const result = auth.isAdmin
      ? await adminApi.testModel(payload)
      : await userModelApi.test(payload)
    if (result.ok) ElMessage.success(`「${row.name}」${result.message}`)
    else ElMessage.warning(result.message)
  } catch {
    /* 拦截器已提示 */
  } finally {
    testing.value = 0
  }
}

async function remove(row: AIModelConfigOut) {
  if (!auth.isAdmin) {
    try {
      await ElMessageBox.confirm(`删除我的模型配置「${row.name}」？`, '确认删除', {
        confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
      })
    } catch {
      return
    }
    try {
      await userModelApi.remove(row.id)
      ElMessage.success('已删除')
      await load()
    } catch {
      /* 拦截器已提示 */
    }
    return
  }
  try {
    await ElMessageBox.confirm(`删除模型配置「${row.name}」？`, '确认删除', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
    })
  } catch {
    return
  }
  try {
    await adminApi.deleteModel(row.id)
    ElMessage.success('已删除')
    await load()
  } catch {
    /* 拦截器已提示 */
  }
}

async function toggle(row: AIModelConfigOut) {
  const next: RowStatus = row.status === 'enabled' ? 'disabled' : 'enabled'
  try {
    if (!auth.isAdmin) {
      await userModelApi.update(row.id, { status: next, is_active: next === 'enabled' })
      ElMessage.info(next === 'disabled' ? `已停用「${row.name}」` : `已启用「${row.name}」`)
      await load()
      return
    }
    await adminApi.updateModel(row.id, {
      name: row.name, provider: row.provider, model: row.model, base_url: row.base_url,
      api_key: null, max_tokens: row.max_tokens, context_length: row.context_length,
      status: next, is_default: row.is_default, remark: row.remark,
    })
    if (next === 'disabled') {
      ElMessage.info(row.is_system_default ? `已停用「${row.name}」，并取消它的系统默认` : `已停用「${row.name}」`)
    } else {
      ElMessage.info(`已启用「${row.name}」；要让它生效还需设为系统默认`)
    }
    await load()
  } catch {
    /* 拦截器已提示 */
  }
}

/** 一键设为默认：管理员设系统默认，普通用户设自己的默认（后端按 Token 隔离） */
async function makeDefault(row: AIModelConfigOut) {
  if (!auth.isAdmin) {
    try {
      await userModelApi.setDefault(row.id)
      ElMessage.success(`已把「${row.name}」设为我的默认模型`)
      await load()
    } catch {
      /* 拦截器已提示 */
    }
    return
  }
  if (row.is_system_default) return
  if (row.status !== 'enabled') {
    ElMessage.warning('请先启用这条配置，再设为系统默认')
    return
  }
  settingDefault.value = row.id
  try {
    await adminApi.setModelDefault(row.id)
    ElMessage.success(`已把「${row.name}」设为系统默认，AI 调用立即生效`)
    await load()
  } catch {
    /* 拦截器已提示（409：没启用 / Key 不可用） */
  } finally {
    settingDefault.value = 0
  }
}

function keyNeedsReentry(row: AIModelConfigOut): boolean {
  return row.key_state === 'damaged' || row.key_state === 'unsupported'
}

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">AI模型配置</h1>
        <p v-if="auth.isAdmin" class="sp-page-desc">
          管理员系统默认：所有用户的 AI 调用都走这里配置的模型。
          这里要「启用 + 设为系统默认」才会被用到，只启用、没设默认的配置不生效。
          API Key 加密存库，只显示打码；改完立即生效，不用重启。
        </p>
      </div>
      <div class="head-actions">
        <el-button type="primary" :icon="'Plus'" @click="openCreate">新增配置</el-button>
      </div>
    </div>

        <!-- 磁盘模型文件扫描：HuggingFace / 魔塔 / Ollama / 散落权重 -->
        <!-- 一键启动引擎后列出的可选模型 -->
        <div class="um-current">
      <span class="um-current-label">当前默认模型：</span>
      <strong>{{ effective?.name || '还没有配置' }}</strong>
      <span v-if="effective?.model" class="sp-muted">{{ effective.model }}</span>
    </div>

    <div class="sp-card">
      <el-table :data="rows" size="default" stripe style="width: 100%">
        <el-table-column prop="name" label="配置名称" min-width="160">
          <template #default="{ row }">
            <!-- 名称与状态标签分成两行固定结构：名字再长也不会把标签挤歪 -->
            <div class="cfg-name-cell">
              <span class="cfg-name" :title="row.name">{{ row.name }}</span>
              <el-tag v-if="row.is_system_default" size="small" type="warning" effect="plain">系统默认</el-tag>
              <el-tag v-else-if="isCurrentDefault(row)" size="small" type="warning" effect="plain">当前默认</el-tag>
              <el-tag v-else-if="row.status === 'enabled'" size="small" type="info" effect="plain">未设默认</el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="provider" label="服务商" width="110">
          <template #default="{ row }">{{ row.provider || '—' }}</template>
        </el-table-column>
        <el-table-column prop="model" label="模型名称" width="150" />
        <el-table-column prop="base_url" label="接口地址" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">{{ row.base_url || '—' }}</template>
        </el-table-column>
        <el-table-column prop="api_key_masked" label="API Key" width="130">
          <template #default="{ row }">
            <span v-if="keyNeedsReentry(row)" class="key-warn">需要重新输入</span>
            <code v-else>{{ row.api_key_masked || '未配置' }}</code>
          </template>
        </el-table-column>
        <el-table-column prop="max_tokens" label="最大输出Token" width="116" align="center" />
        <el-table-column prop="context_length" label="上下文长度" width="112" align="center">
          <template #default="{ row }">{{ row.context_length ?? 32768 }}</template>
        </el-table-column>
        <el-table-column label="图片输入" width="92" align="center">
          <template #default="{ row }">
            <el-tag :type="row.supports_vision ? 'success' : 'info'" effect="plain" size="small">
              {{ row.supports_vision ? '支持' : '不支持' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="推理等级" width="92" align="center">
          <template #default="{ row }">{{ reasoningLabel(row.reasoning_level) }}</template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.status === 'enabled' ? 'success' : 'info'" effect="plain" size="small">
              {{ row.status === 'enabled' ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ row.remark || '—' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="268" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link size="small" :loading="testing === row.id" @click="testRow(row)">测试</el-button>
            <el-button
              v-if="row.status === 'enabled' && !isCurrentDefault(row)"
              link
              size="small"
              :loading="settingDefault === row.id"
              @click="makeDefault(row)"
            >设默认</el-button>
            <el-button link size="small" @click="toggle(row)">{{ row.status === 'enabled' ? '停用' : '启用' }}</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && rows.length === 0" description="没有模型配置，点右上角新增" />
    </div>

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑模型配置' : '新增模型配置'" width="640px" top="5vh" class="um-dialog" destroy-on-close>
      <VendorPicker :presets="presets" :disabled="submitting" @pick="chooseVendor" />
      <el-form ref="formRef" :model="draft" :rules="rules" label-position="top">
        <div class="um-row">
          <el-form-item label="配置名称" prop="name" class="um-col">
            <el-input v-model="draft.name" placeholder="例如：我的主力模型" maxlength="64" />
          </el-form-item>
          <el-form-item label="服务商" class="um-col">
            <el-input v-model="draft.provider" placeholder="选填，例如 zhipu / deepseek / qwen" maxlength="32" />
          </el-form-item>
        </div>
        <el-form-item label="接口地址（API Base）" prop="base_url">
          <el-input :model-value="draft.base_url" @update:model-value="setField('base_url', String($event))" placeholder="服务商文档里的 API 基础地址，例如 https://open.bigmodel.cn/api/paas/v4" maxlength="255" />
        </el-form-item>
        <el-form-item label="模型名" prop="model">
          <el-input :model-value="draft.model" @update:model-value="setField('model', String($event))" placeholder="照服务商的模型标识原样填写，例如 glm-4-flash" maxlength="64" />
        </el-form-item>
        <el-form-item :label="editingId ? 'API Key（留空表示保持原 Key）' : 'API Key'">
          <el-input :model-value="draft.api_key" @update:model-value="setField('api_key', String($event))" type="password" show-password :placeholder="editingId ? '留空继续用已保存的 Key，粘贴新 Key 会覆盖' : '粘贴服务商控制台复制的 Key'" maxlength="255" />
        </el-form-item>
        <div class="um-row">
          <el-form-item label="最大输出 Token" class="um-col">
            <el-input-number :model-value="draft.max_tokens" @update:model-value="setField('max_tokens', Number($event))" :min="64" :max="128000" :step="1024" />
          </el-form-item>
          <el-form-item label="上下文长度" class="um-col">
            <el-input-number :model-value="draft.context_length" @update:model-value="setField('context_length', Number($event))" :min="1024" :max="2000000" :step="1024" />
            <div class="sp-muted">模型一次能吃下的总 token，超出的历史会被自动截掉</div>
          </el-form-item>
        </div>
        <div class="um-row">
          <el-form-item label="支持图片输入" class="um-col">
            <el-switch :model-value="draft.supports_vision" @update:model-value="setField('supports_vision', Boolean($event))" />
            <span class="sp-muted" style="margin-left: var(--s2)">开启后这个模型可以接收图片（多模态）</span>
          </el-form-item>
          <el-form-item label="推理等级" class="um-col">
            <el-radio-group :model-value="draft.reasoning_level" @update:model-value="setField('reasoning_level', $event as 'low' | 'medium' | 'high')">
              <el-radio-button value="low">低</el-radio-button>
              <el-radio-button value="medium">中</el-radio-button>
              <el-radio-button value="high">高</el-radio-button>
            </el-radio-group>
            <div class="sp-muted">等级越高越慢、越贵，复杂任务再调高</div>
          </el-form-item>
        </div>
        <el-form-item :label="useDefaultLabel">
          <el-switch :model-value="draft.is_default" @update:model-value="setField('is_default', Boolean($event))" />
          <span class="sp-muted" style="margin-left: var(--s2)">
            {{ adminHint }}
          </span>
        </el-form-item>
        <el-form-item label="状态">
          <el-radio-group :model-value="draft.status" @update:model-value="setField('status', $event as RowStatus)">
            <el-radio value="enabled">启用</el-radio>
            <el-radio value="disabled">停用</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="备注">
          <el-input :model-value="draft.remark" @update:model-value="setField('remark', String($event))" type="textarea" :rows="2" maxlength="2000" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="um-footer">
          <div class="um-test">
            <div class="um-test-row">
              <el-button :loading="testingDraft" @click="testDraft">测试连接</el-button>
              <span class="sp-muted">
                {{ draftKeyMissing ? '新增配置请先填 API Key（本机模型从上方扫描结果点选会自动填好）' : editingId && !draft.api_key?.trim() ? 'Key 留空，测试用的是已保存的那把' : '测试用的是上面填写的值' }}
              </span>
            </div>
            <div v-if="testResult" class="um-test-result" :class="[testResult.ok ? 'is-ok' : testResult.mode === 'unconfigured' ? 'is-warn' : 'is-bad', { 'is-stale': testStale }]" role="status">
              <strong>{{ testResultTitle(testResult) }}</strong>
              <span>{{ testResult.message }}</span>
              <span v-if="testMeta(testResult)" class="um-test-meta">{{ testMeta(testResult) }}</span>
              <span v-if="testStale" class="um-test-stale">表单在测试之后改过，这份结果已过期，请重新测试</span>
            </div>
          </div>
          <div class="um-footer-actions">
            <el-button @click="dialogVisible = false">取消</el-button>
            <el-button type="primary" :loading="submitting" @click="submit">{{ editingId ? '保存' : '创建' }}</el-button>
          </div>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.head-actions { display: flex; gap: var(--s2); align-items: center; flex-wrap: wrap; }
.cfg-name-cell { display: flex; flex-direction: column; align-items: flex-start; gap: 4px; min-width: 0; }
.cfg-name { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.key-warn { font-size: 13px; font-weight: 500; color: var(--dot-todo); }
.um-current { display: flex; align-items: center; gap: var(--s2); flex-wrap: wrap; padding: 12px 16px; margin-bottom: var(--s4); background: var(--paper-soft, #F5F1E8); border: 1px solid var(--line, #E0D7C4); border-radius: var(--r-row, 8px); }
.um-current strong { font-weight: 500; }
.um-current-label { color: var(--t2, #8B7F6B); }
.local-scan { margin-bottom: var(--s4); }
.local-scan-filter { margin: var(--s2) 0; max-width: 420px; }
.local-scan-svc { margin-top: var(--s3); padding-top: var(--s3); border-top: 1px solid var(--line, #E0D7C4); }
.local-scan-head { display: flex; align-items: center; gap: var(--s2); flex-wrap: wrap; }
.local-scan-head code { font-size: 12px; color: var(--t2, #8B7F6B); }
.local-scan-models { display: flex; gap: 6px; flex-wrap: wrap; margin: var(--s2) 0; max-height: 260px; overflow-y: auto; }
.local-scan-tag { cursor: pointer; }
.scan-model-item { display: inline-flex; align-items: center; gap: 2px; }
.local-scan-ctx { margin-left: 4px; opacity: 0.65; font-size: 11px; }
.scan-vendor { margin-left: 2px; opacity: 0.7; font-size: 11px; }
.proxy-note { color: #BA7517; margin: 4px 0 var(--s2); }
.local-scan-foot { display: flex; align-items: center; gap: var(--s2); flex-wrap: wrap; }
.scan-section { margin-top: var(--s3); padding: var(--s3); border: 1px solid var(--line, #E0D7C4); border-radius: var(--r-row, 8px); background: var(--paper-soft, #F5F1E8); }
.scan-section-title { display: flex; align-items: center; gap: var(--s2); flex-wrap: wrap; }
.scan-section-title strong { font-weight: 600; }
.scan-section-dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; flex: none; }
.scan-section-dot.local { background: #0F6E56; }
.scan-section-dot.proxy { background: #BA7517; }
.scan-section-hint { margin: 6px 0 var(--s2); font-size: 12px; }
.scan-empty { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 8px 0; }
.stopped-tag { cursor: help; }
.disk-group { margin-top: var(--s3); padding-top: var(--s3); border-top: 1px solid var(--line, #E0D7C4); }
.disk-group-head { display: flex; align-items: center; gap: var(--s2); margin-bottom: var(--s2); }
.disk-model-list { display: flex; flex-direction: column; gap: 6px; max-height: 300px; overflow-y: auto; }
.disk-model-row { display: flex; align-items: center; gap: var(--s2); flex-wrap: wrap; padding: 8px 10px; border: 1px solid var(--line, #E0D7C4); border-radius: var(--r-row, 8px); }
.disk-model-info { display: flex; align-items: center; gap: var(--s2); flex-wrap: wrap; flex: 1; min-width: 0; }
.disk-model-name { font-weight: 600; word-break: break-all; }
.disk-model-ops { flex: none; }
.disk-model-path { width: 100%; font-size: 11px; color: var(--t2, #8B7F6B); word-break: break-all; }
.disk-empty { padding: 6px 0; }
.disk-tip { margin-top: var(--s3); font-size: 12px; }
.disk-tip code { font-size: 11px; }
.um-row { display: flex; gap: var(--s4); }
.um-col { flex: 1; min-width: 0; }
.um-footer { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--s4); }
.um-test { flex: 1; text-align: left; }
.um-test-row { display: flex; align-items: center; gap: var(--s2); flex-wrap: wrap; }
.um-test-result { display: flex; flex-direction: column; gap: 3px; margin-top: 10px; padding: 10px 12px; border: 1px solid var(--line, #E0D7C4); border-radius: var(--r-row, 8px); background: var(--paper-soft, #F5F1E8); font-size: 13px; }
.um-test-result strong { font-weight: 500; }
.um-test-result.is-ok { background: var(--done-wash, #EAF0EA); border-color: var(--done-line, #C6D6C9); }
.um-test-result.is-stale { opacity: .72; }
.um-test-meta { font-size: 12px; color: var(--t2, #8B7F6B); word-break: break-all; }
.um-test-stale { font-size: 12px; color: var(--dot-todo, #A8703C); }
.um-footer-actions { display: flex; gap: var(--s2); flex-shrink: 0; }
.um-dialog :deep(.el-dialog__body) { max-height: calc(100vh - 270px); overflow-y: auto; }
</style>
