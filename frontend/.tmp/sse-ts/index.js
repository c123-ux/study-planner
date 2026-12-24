"use strict";
var __createBinding = (this && this.__createBinding) || (Object.create ? (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    var desc = Object.getOwnPropertyDescriptor(m, k);
    if (!desc || ("get" in desc ? !m.__esModule : desc.writable || desc.configurable)) {
      desc = { enumerable: true, get: function() { return m[k]; } };
    }
    Object.defineProperty(o, k2, desc);
}) : (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    o[k2] = m[k];
}));
var __setModuleDefault = (this && this.__setModuleDefault) || (Object.create ? (function(o, v) {
    Object.defineProperty(o, "default", { enumerable: true, value: v });
}) : function(o, v) {
    o["default"] = v;
});
var __importStar = (this && this.__importStar) || (function () {
    var ownKeys = function(o) {
        ownKeys = Object.getOwnPropertyNames || function (o) {
            var ar = [];
            for (var k in o) if (Object.prototype.hasOwnProperty.call(o, k)) ar[ar.length] = k;
            return ar;
        };
        return ownKeys(o);
    };
    return function (mod) {
        if (mod && mod.__esModule) return mod;
        var result = {};
        if (mod != null) for (var k = ownKeys(mod), i = 0; i < k.length; i++) if (k[i] !== "default") __createBinding(result, mod, k[i]);
        __setModuleDefault(result, mod);
        return result;
    };
})();
Object.defineProperty(exports, "__esModule", { value: true });
exports.chatApi = exports.userModelApi = exports.adminApi = exports.reviewApi = exports.statsApi = exports.checkinApi = exports.taskApi = exports.planApi = exports.knowledgeApi = exports.materialApi = exports.dictApi = exports.goalApi = exports.authApi = void 0;
exports.parseSseBuffer = parseSseBuffer;
const client_1 = __importStar(require("./client"));
// ---------- 认证 ----------
exports.authApi = {
    register: (username, password) => client_1.default.post('/api/auth/register', { username, password }).then((r) => r.data),
    login: (username, password) => client_1.default.post('/api/auth/login', { username, password }).then((r) => r.data),
    me: () => client_1.default.get('/api/auth/me').then((r) => r.data),
};
exports.goalApi = {
    list: (params) => client_1.default.get('/api/goals', { params }).then((r) => r.data),
    create: (payload) => client_1.default.post('/api/goals', payload).then((r) => r.data),
    get: (id) => client_1.default.get(`/api/goals/${id}`).then((r) => r.data),
    update: (id, payload) => client_1.default.put(`/api/goals/${id}`, payload).then((r) => r.data),
    previewDelete: (id) => client_1.default
        .delete(`/api/goals/${id}`, { params: { preview: true } })
        .then((r) => r.data),
    remove: (id) => client_1.default
        .delete(`/api/goals/${id}`, { params: { preview: false } })
        .then((r) => r.data),
};
// ---------- 字典下拉（公开只读，仅启用项） ----------
exports.dictApi = {
    directions: () => client_1.default.get('/api/dicts/directions').then((r) => r.data),
    categories: () => client_1.default.get('/api/dicts/material-categories').then((r) => r.data),
};
// ---------- 资料 ----------
exports.materialApi = {
    upload: (goalId, file, categoryId) => {
        const fd = new FormData();
        fd.append('goal_id', String(goalId));
        if (categoryId != null)
            fd.append('category_id', String(categoryId));
        fd.append('file', file);
        return client_1.default
            .post('/api/materials/upload', fd, {
            headers: { 'Content-Type': 'multipart/form-data' },
        })
            .then((r) => r.data);
    },
    list: (params) => client_1.default.get('/api/materials', { params }).then((r) => r.data),
    get: (id) => client_1.default.get(`/api/materials/${id}`).then((r) => r.data),
    remove: (id) => client_1.default.delete(`/api/materials/${id}`).then((r) => r.data),
};
// ---------- 知识点 ----------
exports.knowledgeApi = {
    extract: (goalId, materialId, replace = true) => client_1.default
        .post('/api/knowledge/extract', {
        goal_id: goalId,
        material_id: materialId ?? null,
        replace,
    })
        .then((r) => r.data),
    list: (params) => client_1.default.get('/api/knowledge', { params }).then((r) => r.data),
    remove: (id) => client_1.default.delete(`/api/knowledge/${id}`).then((r) => r.data),
};
// ---------- 计划 ----------
exports.planApi = {
    generate: (goalId, days, startDate, replace = true) => client_1.default
        .post('/api/plans/generate', {
        goal_id: goalId,
        days,
        start_date: startDate ?? null,
        replace,
    })
        .then((r) => r.data),
    list: (params) => client_1.default.get('/api/plans', { params }).then((r) => r.data),
    get: (id) => client_1.default.get(`/api/plans/${id}`).then((r) => r.data),
    remove: (id) => client_1.default.delete(`/api/plans/${id}`).then((r) => r.data),
};
// ---------- 任务 ----------
exports.taskApi = {
    list: (params) => client_1.default.get('/api/tasks', { params }).then((r) => r.data),
    today: (goalId) => client_1.default
        .get('/api/tasks/today', { params: goalId ? { goal_id: goalId } : {} })
        .then((r) => r.data),
    get: (id) => client_1.default.get(`/api/tasks/${id}`).then((r) => r.data),
    setStatus: (id, status) => client_1.default.put(`/api/tasks/${id}/status`, { status }).then((r) => r.data),
};
// ---------- 打卡 ----------
exports.checkinApi = {
    create: (taskId, note) => client_1.default
        .post('/api/checkins', { task_id: taskId, note: note ?? null })
        .then((r) => r.data),
    list: (params) => client_1.default.get('/api/checkins', { params }).then((r) => r.data),
    remove: (id) => client_1.default.delete(`/api/checkins/${id}`).then((r) => r.data),
    removeByTask: (taskId) => client_1.default.delete(`/api/checkins/by-task/${taskId}`).then((r) => r.data),
};
// ---------- 进度 ----------
exports.statsApi = {
    overview: (goalId) => client_1.default
        .get('/api/stats/overview', { params: goalId ? { goal_id: goalId } : {} })
        .then((r) => r.data),
};
// ---------- 复盘 ----------
exports.reviewApi = {
    generate: (goalId, periodStart, periodEnd, extraNote) => client_1.default
        .post('/api/reviews/generate', {
        goal_id: goalId,
        period_start: periodStart ?? null,
        period_end: periodEnd ?? null,
        extra_note: extraNote ?? null,
    })
        .then((r) => r.data),
    list: (params) => client_1.default.get('/api/reviews', { params }).then((r) => r.data),
    get: (id) => client_1.default.get(`/api/reviews/${id}`).then((r) => r.data),
    remove: (id) => client_1.default.delete(`/api/reviews/${id}`).then((r) => r.data),
};
// ---------- 管理配置（仅管理员，越权由后端 404） ----------
exports.adminApi = {
    // 学习方向
    listDirections: (params) => client_1.default.get('/api/admin/directions', { params }).then((r) => r.data),
    createDirection: (payload) => client_1.default.post('/api/admin/directions', payload).then((r) => r.data),
    updateDirection: (id, payload) => client_1.default.put(`/api/admin/directions/${id}`, payload).then((r) => r.data),
    deleteDirection: (id) => client_1.default.delete(`/api/admin/directions/${id}`).then((r) => r.data),
    // 资料分类
    listCategories: (params) => client_1.default.get('/api/admin/material-categories', { params }).then((r) => r.data),
    createCategory: (payload) => client_1.default.post('/api/admin/material-categories', payload).then((r) => r.data),
    updateCategory: (id, payload) => client_1.default.put(`/api/admin/material-categories/${id}`, payload).then((r) => r.data),
    deleteCategory: (id) => client_1.default.delete(`/api/admin/material-categories/${id}`).then((r) => r.data),
    // AI 模型配置
    listModels: () => client_1.default.get('/api/admin/ai-models').then((r) => r.data),
    createModel: (payload) => client_1.default.post('/api/admin/ai-models', payload).then((r) => r.data),
    updateModel: (id, payload) => client_1.default.put(`/api/admin/ai-models/${id}`, payload).then((r) => r.data),
    deleteModel: (id) => client_1.default.delete(`/api/admin/ai-models/${id}`).then((r) => r.data),
    testModel: (payload) => client_1.default.post('/api/admin/ai-models/test', payload).then((r) => r.data),
    /** 一键设为系统默认（启用 + 默认，同刻只有一条）；停用或 Key 不健康后端会 409 */
    setModelDefault: (id) => client_1.default.post(`/api/admin/ai-models/${id}/default`).then((r) => r.data),
    /** 扫描本机已部署的模型（Ollama / LM Studio / llama.cpp / vLLM 等） */
    scanLocalModels: () => client_1.default.get('/api/admin/ai-models/local-scan').then((r) => r.data),
    /** 扫描磁盘上所有渠道的模型文件（Ollama / HuggingFace / 魔塔 / 散落权重） */
    scanDiskModels: () => client_1.default.get('/api/admin/ai-models/disk-models').then((r) => r.data),
    /** 一键启动本地推理引擎并列出可配置的模型 */
    startEngine: (payload) => client_1.default.post('/api/admin/ai-models/start-engine', payload).then((r) => r.data),
    // Prompt 模板
    listPrompts: (params) => client_1.default.get('/api/admin/prompts', { params }).then((r) => r.data),
    createPrompt: (payload) => client_1.default.post('/api/admin/prompts', payload).then((r) => r.data),
    updatePrompt: (id, payload) => client_1.default.put(`/api/admin/prompts/${id}`, payload).then((r) => r.data),
    deletePrompt: (id) => client_1.default.delete(`/api/admin/prompts/${id}`).then((r) => r.data),
    // AI 调用日志
    listLogs: (params) => client_1.default.get('/api/admin/ai-logs', { params }).then((r) => r.data),
    logStats: () => client_1.default.get('/api/admin/ai-logs/stats').then((r) => r.data),
    deleteLog: (id) => client_1.default.delete(`/api/admin/ai-logs/${id}`).then((r) => r.data),
    // 用户信息管理
    listUsers: (params) => client_1.default.get('/api/admin/users', { params }).then((r) => r.data),
    setUserActive: (id, isActive) => client_1.default.put(`/api/admin/users/${id}/active`, { is_active: isActive }).then((r) => r.data),
};
// ---------- 用户个人模型配置（按 Token 隔离，优先于全局） ----------
exports.userModelApi = {
    list: () => client_1.default.get('/api/user-models').then((r) => r.data),
    create: (payload) => client_1.default.post('/api/user-models', payload).then((r) => r.data),
    update: (id, payload) => client_1.default.put(`/api/user-models/${id}`, payload).then((r) => r.data),
    remove: (id) => client_1.default.delete(`/api/user-models/${id}`).then((r) => r.data),
    setDefault: (id) => client_1.default.post(`/api/user-models/${id}/default`).then((r) => r.data),
    clearKey: (id) => client_1.default
        .put(`/api/user-models/${id}`, { clear_api_key: true })
        .then((r) => r.data),
    test: (payload) => client_1.default.post('/api/user-models/test', payload).then((r) => r.data),
    effective: () => client_1.default.get('/api/user-models/effective').then((r) => r.data),
    vendors: () => client_1.default.get('/api/user-models/vendors').then((r) => r.data),
};
// ---------- 持久化聊天（第四阶段） ----------
exports.chatApi = {
    listSessions: () => client_1.default.get('/api/chat/sessions').then((r) => r.data),
    createSession: (title, modelKey) => client_1.default
        .post('/api/chat/sessions', { title: title ?? null, model_key: modelKey ?? null })
        .then((r) => r.data),
    renameSession: (id, title) => client_1.default.patch(`/api/chat/sessions/${id}`, { title }).then((r) => r.data),
    deleteSession: (id) => client_1.default.delete(`/api/chat/sessions/${id}`).then((r) => r.data),
    listMessages: (sessionId) => client_1.default.get(`/api/chat/sessions/${sessionId}/messages`).then((r) => r.data),
    /** 可用模型列表（后端算好：健康个人 + 健康系统 + 可用环境变量） */
    listModels: () => client_1.default.get('/api/chat/models').then((r) => r.data),
    /** 给会话换模型，后续发送都用它 */
    setSessionModel: (id, modelKey) => client_1.default
        .put(`/api/chat/sessions/${id}/model`, { model_key: modelKey })
        .then((r) => r.data),
    /**
     * SSE 流式发消息。用原生 fetch + ReadableStream，自己解析 data: 帧。
     * onEvent 每帧回调；返回 AbortController 供取消（断线/用户点停止）。
     *
     * 可靠性约定：
     * - 帧分隔兼容 \n\n 与 \r\n\r\n（代理/中间件可能改写换行）
     * - 流结束时缓冲区里的残帧也会被解析，不丢最后一帧
     * - 401 清 Token 并跳登录页
     * - 用户主动取消静默处理，不弹错误
     * - 流意外结束且没收到 persisted 时，补一个 persisted 让界面退出「生成中」
     */
    streamMessage(sessionId, content, onEvent, modelKey, reasoningLevel) {
        const controller = new AbortController();
        const token = sessionStorage.getItem(client_1.TOKEN_KEY);
        let sawPersisted = false;
        const emit = (ev) => {
            if (ev.type === 'persisted')
                sawPersisted = true;
            onEvent(ev);
        };
        fetch(`/api/chat/sessions/${sessionId}/messages/stream`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                ...(token ? { Authorization: `Bearer ${token}` } : {}),
            },
            body: JSON.stringify({
                content,
                model_key: modelKey ?? null,
                reasoning_level: reasoningLevel ?? null,
            }),
            signal: controller.signal,
        })
            .then(async (resp) => {
            if (resp.status === 401) {
                sessionStorage.removeItem(client_1.TOKEN_KEY);
                sessionStorage.removeItem(client_1.USER_KEY);
                if (!location.hash.includes('/login'))
                    location.hash = '#/login';
                emit({ type: 'error', message: '登录已过期，请重新登录', mode: 'error' });
                return;
            }
            if (!resp.ok || !resp.body) {
                let detail = `请求失败（${resp.status}）`;
                try {
                    const data = await resp.json();
                    if (typeof data?.detail === 'string')
                        detail = data.detail;
                }
                catch {
                    /* 非 JSON 响应，保留状态码文案 */
                }
                emit({ type: 'error', message: detail, mode: 'error' });
                return;
            }
            const reader = resp.body.getReader();
            const decoder = new TextDecoder('utf-8');
            let buffer = '';
            while (true) {
                const { done, value } = await reader.read();
                if (done)
                    break;
                buffer += decoder.decode(value, { stream: true });
                buffer = parseSseBuffer(buffer, emit);
            }
            // 流结束：解码器收尾 + 解析残留帧（最后一帧可能没有结尾空行）
            buffer += decoder.decode();
            buffer = parseSseBuffer(buffer, emit);
            if (buffer.trim())
                parseSseBuffer(buffer + '\n\n', emit);
            if (!sawPersisted)
                emit({ type: 'persisted', message_id: null, mode: 'error' });
        })
            .catch((err) => {
            if (err?.name === 'AbortError') {
                // 用户主动取消：后端会落 mode=cancelled，界面已由 stop() 复位，这里静默
                return;
            }
            emit({ type: 'error', message: '连接中断，请重试', mode: 'error' });
            if (!sawPersisted)
                emit({ type: 'persisted', message_id: null, mode: 'error' });
        });
        return controller;
    },
};
/**
 * 从缓冲区切出所有完整 SSE 帧并回调，返回剩余未成帧的字符串。
 * 纯函数，便于单测；兼容 \n\n 与 \r\n\r\n。
 */
function parseSseBuffer(buffer, onEvent) {
    let rest = buffer;
    while (true) {
        const lf = rest.indexOf('\n\n');
        const crlf = rest.indexOf('\r\n\r\n');
        if (lf === -1 && crlf === -1)
            break;
        let idx = -1;
        let sep = 2;
        if (crlf !== -1 && (lf === -1 || crlf < lf)) {
            idx = crlf;
            sep = 4;
        }
        else {
            idx = lf;
            sep = 2;
        }
        const frame = rest.slice(0, idx);
        rest = rest.slice(idx + sep);
        // 一帧可能有多行 data:，按 SSE 规范用换行拼接
        const dataLines = frame
            .split(/\r?\n/)
            .filter((l) => l.startsWith('data:'))
            .map((l) => l.slice(5).replace(/^ /, ''));
        if (!dataLines.length)
            continue;
        const payload = dataLines.join('\n').trim();
        if (!payload || payload === '[DONE]')
            continue;
        try {
            onEvent(JSON.parse(payload));
        }
        catch {
            // 单帧坏掉不影响整条流
        }
    }
    return rest;
}
