<script setup lang="ts">
/**
 * 学习卡：真正把一个知识点学懂的地方。
 * 原文摘录 → AI 讲解 → 自测题 → 我的笔记 → 标记掌握。
 */
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { learnApi } from '../api'
import type { KnowledgePointOut, LearnExplainOut, LearnProgressOut } from '../api/types'
import AiLoading from './AiLoading.vue'
import StudyTimer from './StudyTimer.vue'

const props = defineProps<{ modelValue: boolean; point: KnowledgePointOut | null }>()
const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'changed'): void
  (e: 'ask', payload: { title: string; note: string }): void
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit('update:modelValue', v),
})

const progress = ref<LearnProgressOut | null>(null)
const note = ref('')
const explain = ref<LearnExplainOut | null>(null)
const explaining = ref(false)
const saving = ref(false)
const showAnswers = ref<Record<number, boolean>>({})

async function onTimerChanged() {
  await loadProgress()
  emit('changed')
}

const status = computed(() => progress.value?.status ?? 'learning')

async function loadProgress() {
  const p = props.point
  if (!p) return
  explain.value = null
  showAnswers.value = {}
  try {
    const all = await learnApi.progress()
    progress.value = all.find((x) => x.knowledge_point_id === p.id) ?? null
    note.value = progress.value?.note ?? ''
    // 恢复上次的讲解快照：再次打开学习卡时接着学，而不是从头再来
    if (progress.value?.last_explain) {
      try {
        const snap = JSON.parse(progress.value.last_explain)
        explain.value = {
          ok: true,
          message: '',
          mode: 'saved',
          explanation: snap.explanation || '',
          examples: snap.examples || [],
          quiz: snap.quiz || [],
        }
      } catch {
        /* 快照损坏就忽略，重新生成 */
      }
    }
  } catch {
    progress.value = null
    note.value = ''
  }
}

watch(
  () => [props.modelValue, props.point?.id] as const,
  ([open]) => {
    if (open) void loadProgress()
  },
)

async function generate() {
  if (!props.point || explaining.value) return
  explaining.value = true
  try {
    const res = await learnApi.explain(props.point.id)
    if (res.ok) {
      explain.value = res
    } else {
      ElMessage.error(res.message || '讲解生成失败')
    }
  } catch {
    /* 拦截器已提示 */
  } finally {
    explaining.value = false
  }
}

async function save(nextStatus: 'learning' | 'mastered') {
  if (!props.point || saving.value) return
  saving.value = true
  try {
    progress.value = await learnApi.saveProgress({
      knowledge_point_id: props.point.id,
      status: nextStatus,
      note: note.value,
    })
    ElMessage.success(nextStatus === 'mastered' ? '已标记为掌握' : '学习记录已保存')
    emit('changed')
  } catch {
    /* 拦截器已提示 */
  } finally {
    saving.value = false
  }
}

/** 复制到剪贴板：剪贴板 API 不可用时退回 execCommand */
async function copyText(content: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(content)
    return true
  } catch {
    const ta = document.createElement('textarea')
    ta.value = content
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    try { document.execCommand('copy') } catch { /* ignore */ }
    document.body.removeChild(ta)
    return true
  }
}

/** 复制笔记：只复制用户自己写在笔记框里的内容，交由用户拿去向 AI 助手继续询问。
 *  复制的同时顺手保存到学习记录，下次打开学习卡时笔记不丢。 */
async function copyNote() {
  if (saving.value) return
  const content = note.value.trim()
  if (!content) {
    ElMessage.info('笔记还是空的，先写一些内容再复制')
    return
  }
  await copyText(content)
  saving.value = true
  try {
    await learnApi.saveProgress({
      knowledge_point_id: props.point!.id,
      status: progress.value?.status ?? 'learning',
      note: content,
    })
    ElMessage.success('笔记已复制，可以拿去向 AI 助手继续询问')
    emit('changed')
  } catch {
    ElMessage.success('笔记已复制，可以拿去向 AI 助手继续询问')
  } finally {
    saving.value = false
  }
}

/** 汇总学习内容：资料原文 → 知识点题目 → AI 讲解 → 自测题与答案，有用户笔记再放最后。
 *  复制后可拿去向 AI 助手继续提问。 */
const summaryText = computed(() => {
  const p = props.point
  if (!p) return ''
  const lines: string[] = []
  lines.push(`【知识点】${p.title}`)
  if (p.summary) lines.push(`【说明】${p.summary}`)
  lines.push('【资料原文】')
  lines.push(p.source_excerpt || '（这条知识点没有保存原文摘录）')
  if (explain.value) {
    lines.push('【AI 讲解】')
    lines.push(explain.value.explanation || '（暂无讲解）')
    if (explain.value.examples.length) {
      lines.push('【例子】')
      explain.value.examples.forEach((e, i) => lines.push(`${i + 1}. ${e}`))
    }
    if (explain.value.quiz.length) {
      lines.push('【自测题与参考答案】')
      explain.value.quiz.forEach((q, i) => {
        lines.push(`${i + 1}. ${q.question}`)
        if (q.hint) lines.push(`   提示：${q.hint}`)
        lines.push(`   参考答案：${q.answer || '（模型没有给参考答案）'}`)
      })
    }
  }
  const myNote = note.value.trim()
  if (myNote) {
    lines.push('【我的笔记】')
    lines.push(myNote)
  }
  return lines.join('\n')
})

/** 复制学习汇总：复制卡内的完整学习内容，与用户自己的笔记复制分开 */
async function copySummary() {
  if (saving.value) return
  const content = summaryText.value
  if (!content.trim()) {
    ElMessage.info('还没有可复制的学习内容，先点「AI 讲解并出题」')
    return
  }
  await copyText(content)
  ElMessage.success('学习内容已复制，可以拿去向 AI 助手继续提问')
}
</script>

<template>
  <el-dialog v-model="visible" width="760px" class="study-dialog" top="4vh" destroy-on-close>
    <template #header>
      <div class="study-head">
        <h3 class="study-title">{{ point?.title || '学习知识点' }}</h3>
        <span class="study-status" :class="status">
          {{ status === 'mastered' ? '已掌握' : '学习中' }}
        </span>
      </div>
    </template>

    <div v-if="point" class="study-body">
      <!-- 真实学习计时栏：正计时 / 倒计时番茄钟，与手机端一致 -->
      <StudyTimer variant="compact" :knowledge-point-id="point?.id ?? null" @changed="onTimerChanged" />

      <section class="study-sec">
        <div class="study-label">资料原文</div>
        <blockquote class="study-quote">{{ point.source_excerpt || '（这条知识点没有保存原文摘录）' }}</blockquote>
        <p v-if="point.summary" class="study-summary">{{ point.summary }}</p>
      </section>

      <section class="study-sec">
        <div class="study-actions">
          <el-button type="primary" :loading="explaining" :icon="'MagicStick'" @click="generate">
            {{ explain ? '重新讲解' : 'AI 讲解并出题' }}
          </el-button>
          <span class="study-hint">
            {{ explain && progress?.last_explain ? '这是上次学习的讲解，接着往下看' : '基于这个知识点本身讲解，不编造资料外的内容' }}
          </span>
        </div>

        <AiLoading v-if="explaining" :detail="'AI 正在讲解这个知识点并出题'" />
        <div v-else-if="explain" class="study-result">
          <section class="result-block">
            <div class="study-label">白话讲解</div>
            <p class="study-explain">{{ explain.explanation }}</p>
          </section>

          <section v-if="explain.examples.length" class="result-block">
            <div class="study-label">举个例子</div>
            <ul class="study-examples">
              <li v-for="(e, i) in explain.examples" :key="i">{{ e }}</li>
            </ul>
          </section>

          <section v-if="explain.quiz.length" class="result-block">
            <div class="study-label">自测一下</div>
            <div v-for="(q, i) in explain.quiz" :key="i" class="study-quiz">
              <div class="quiz-q">{{ i + 1 }}. {{ q.question }}</div>
              <div class="quiz-tools">
                <span v-if="showAnswers[i] && q.hint" class="quiz-hint">提示：{{ q.hint }}</span>
                <button type="button" class="quiz-toggle" @click="showAnswers[i] = !showAnswers[i]">
                  {{ showAnswers[i] ? '收起答案' : '查看答案' }}
                </button>
              </div>
              <div v-if="showAnswers[i]" class="quiz-a">{{ q.answer || '（模型没有给参考答案）' }}</div>
            </div>
          </section>
          <p v-if="explain.mode === 'mock'" class="study-mock">当前是演示讲解；配置真实模型后重新生成即为真实结果。</p>
        </div>
      </section>

      <section class="study-sec">
        <div class="study-label">我的笔记</div>
        <el-input v-model="note" type="textarea" :rows="3" placeholder="用自己的话写一遍，记得更牢" />
      </section>
    </div>

    <template #footer>
      <button type="button" class="ask-btn" @click="emit('ask', { title: point?.title || '', note: note })">带着笔记去问 AI 助手 →</button>
      <el-button :loading="saving" @click="copyNote">复制笔记</el-button>
      <el-button :loading="saving" @click="copySummary">复制学习内容</el-button>
      <el-button type="primary" :loading="saving" @click="save(status === 'mastered' ? 'learning' : 'mastered')">
        {{ status === 'mastered' ? '标为学习中' : '标记掌握' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.study-head { display: flex; align-items: center; gap: 10px; padding-right: 24px; }
.study-title { font-family: var(--font-serif); font-size: 19px; font-weight: 600; margin: 0; color: var(--ink); }
.study-status { font-size: 11px; padding: 2px 9px; border-radius: 999px; border: 1px solid var(--line); color: var(--t3); }
.study-status.mastered { color: var(--dot-done); border-color: var(--dot-done); background: var(--done-wash); }
.study-body { max-height: 62vh; overflow-y: auto; padding: 0 4px; }
.study-sec { margin-bottom: 20px; }
.study-label { font-size: 12px; font-weight: 600; color: var(--t2); letter-spacing: 0.06em; margin-bottom: 7px; }
.study-quote {
  margin: 0;
  padding: 12px 14px;
  border-left: 3px solid var(--accent);
  background: var(--paper-soft);
  border-radius: 0 var(--r-row) var(--r-row) 0;
  font-size: 13px;
  line-height: 1.85;
  color: var(--t2);
}
.study-summary { margin: 9px 0 0; font-size: 13px; line-height: 1.8; color: var(--t2); }
.study-actions { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.study-hint, .study-mock { font-size: 12px; color: var(--t3); }
.study-result { margin-top: 14px; }
.result-block {
  padding: 12px 14px;
  background: var(--paper-soft);
  border: 1px solid var(--line);
  border-radius: var(--r-row);
  margin-bottom: 12px;
}
.result-block .study-label { margin-bottom: 10px; }
.study-explain { font-size: 14px; line-height: 1.95; color: var(--ink); margin: 0; text-align: justify; }
.study-examples { margin: 0; padding-left: 20px; font-size: 13px; line-height: 1.85; color: var(--t2); }
.study-examples li { margin-bottom: 8px; }
.study-examples li:last-child { margin-bottom: 0; }
.study-quiz {
  border: 1px solid var(--line-soft);
  border-radius: var(--r-key);
  padding: 10px 12px;
  margin-bottom: 10px;
  background: var(--paper);
}
.study-quiz:last-child { margin-bottom: 0; }
.quiz-q { font-size: 13px; color: var(--ink); line-height: 1.7; }
.quiz-tools { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 4px; }
.quiz-hint { font-size: 11px; color: var(--t3); }
.quiz-toggle { border: none; background: transparent; color: var(--accent); font-size: 12px; cursor: pointer; padding: 2px 0; }
.quiz-a { margin-top: 6px; padding-top: 6px; border-top: 1px solid var(--line-soft); font-size: 12.5px; color: var(--t2); line-height: 1.75; }
.ask-btn { margin-right: auto; border: none; background: transparent; color: var(--accent); font-size: 12px; cursor: pointer; padding: 0; }
:deep(.el-dialog__footer) { display: flex; align-items: center; gap: var(--s2); }
</style>
