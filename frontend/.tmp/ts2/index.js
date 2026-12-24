import http, { TOKEN_KEY, USER_KEY } from './client';
// ---------- 认证 ----------
export const authApi = {
    register: (username, password) => http.post('/api/auth/register', { username, password }).then((r) => r.data),
    login: (username, password) => http.post('/api/auth/login', { username, password }).then((r) => r.data),
    me: () => http.get('/api/auth/me').then((r) => r.data),
};
export const goalApi = {
    list: (params) => http.get('/api/goals', { params }).then((r) => r.data),
    create: (payload) => http.post('/api/goals', payload).then((r) => r.data),
    get: (id) => http.get(`/api/goals/${id}`).then((r) => r.data),
    update: (id, payload) => http.put(`/api/goals/${id}`, payload).then((r) => r.data),
    previewDelete: (id) => http
        .delete(`/api/goals/${id}`, { params: { preview: true } })
        .then((r) => r.data),
    remove: (id) => http
        .delete(`/api/goals/${id}`, { params: { preview: false } })
        .then((r) => r.data),
};
// ---------- 字典下拉（公开只读，仅启用项） ----------
export const dictApi = {
    directions: () => http.get('/api/dicts/directions').then((r) => r.data),
    categories: () => http.get('/api/dicts/material-categories').then((r) => r.data),
};
// ---------- 资料 ----------
export const materialApi = {
    upload: (goalId, file, categoryId) => {
        const fd = new FormData();
        fd.append('goal_id', String(goalId));
        if (categoryId != null)
            fd.append('category_id', String(categoryId));
        fd.append('file', file);
        return http
            .post('/api/materials/upload', fd, {
            headers: { 'Content-Type': 'multipart/form-data' },
        })
            .then((r) => r.data);
    },
    list: (params) => http.get('/api/materials', { params }).then((r) => r.data),
    get: (id) => http.get(`/api/materials/${id}`).then((r) => r.data),
    remove: (id) => http.delete(`/api/materials/${id}`).then((r) => r.data),
};
// ---------- 知识点 ----------
export const knowledgeApi = {
    extract: (goalId, materialId, replace = true) => http
        .post('/api/knowledge/extract', {
        goal_id: goalId,
        material_id: materialId ?? null,
        replace,
    })
        .then((r) => r.data),
    list: (params) => http.get('/api/knowledge', { params }).then((r) => r.data),
    remove: (id) => http.delete(`/api/knowledge/${id}`).then((r) => r.data),
};
// ---------- 计划 ----------
export const planApi = {
    generate: (goalId, days, startDate, replace = true) => http
        .post('/api/plans/generate', {
        goal_id: goalId,
        days,
        start_date: startDate ?? null,
        replace,
    })
        .then((r) => r.data),
    list: (params) => http.get('/api/plans', { params }).then((r) => r.data),
    get: (id) => http.get(`/api/plans/${id}`).then((r) => r.data),
    remove: (id) => http.delete(`/api/plans/${id}`).then((r) => r.data),
};
// ---------- 任务 ----------
export const taskApi = {
    list: (params) => http.get('/api/tasks', { params }).then((r) => r.data),
    today: (goalId) => http
        .get('/api/tasks/today', { params: goalId ? { goal_id: goalId } : {} })
        .then((r) => r.data),
    get: (id) => http.get(`/api/tasks/${id}`).then((r) => r.data),
    setStatus: (id, status) => http.put(`/api/tasks/${id}/status`, { status }).then((r) => r.data),
};
// ---------- 打卡 ----------
export const checkinApi = {
    create: (taskId, note) => http
        .post('/api/checkins', { task_id: taskId, note: note ?? null })
        .then((r) => r.data),
    list: (params) => http.get('/api/checkins', { params }).then((r) => r.data),
    remove: (id) => http.delete(`/api/checkins/${id}`).then((r) => r.data),
    removeByTask: (taskId) => http.delete(`/api/checkins/by-task/${taskId}`).then((r) => r.data),
};
// ---------- 进度 ----------
export const statsApi = {
    overview: (goalId) => http
        .get('/api/stats/overview', { params: goalId ? { goal_id: goalId } : {} })
        .then((r) => r.data),
};
// ---------- 复盘 ----------
export const reviewApi = {
    generate: (goalId, periodStart, periodEnd, extraNote) => http
        .post('/api/reviews/generate', {
        goal_id: goalId,
        period_start: periodStart ?? null,
        period_end: periodEnd ?? null,
        extra_note: extraNote ?? null,
    })
        .then((r) => r.data),
    list: (params) => http.get('/api/reviews', { params }).then((r) => r.data),
    get: (id) => http.get(`/api/reviews/${id}`).then((r) => r.data),
    remove: (id) => http.delete(`/api/reviews/${id}`).then((r) => r.data),
};
// ---------- 管理配置（仅管理员，越权由后端 404） ----------
export const adminApi = {
    // 学习方向
    listDirections: (params) => http.get('/api/admin/directions', { params }).then((r) => r.data),
    createDirection: (payload) => http.post('/api/admin/directions', payload).then((r) => r.data),
    updateDirection: (id, payload) => http.put(`/api/admin/directions/${id}`, payload).then((r) => r.data),
    deleteDirection: (id) => http.delete(`/api/admin/directions/${id}`).then((r) => r.data),
    // 资料分类
    listCategories: (params) => http.get('/api/admin/material-categories', { params }).then((r) => r.data),
    createCategory: (payload) => http.post('/api/admin/material-categories', payload).then((r) => r.data),
    updateCategory: (id, payload) => http.put(`/api/admin/material-categories/${id}`, payload).then((r) => r.data),
    deleteCategory: (id) => http.delete(`/api/admin/material-categories/${id}`).then((r) => r.data),
    // AI 模型配置
    listModels: () => http.get('/api/admin/ai-models').then((r) => r.data),
    createModel: (payload) => http.post('/api/admin/ai-models', payload).then((r) => r.data),
    updateModel: (id, payload) => http.put(`/api/admin/ai-models/${id}`, payload).then((r) => r.data),
    deleteModel: (id) => http.delete(`/api/admin/ai-models/${id}`).then((r) => r.data),
    testModel: (payload) => http.post('/api/admin/ai-models/test', payload).then((r) => r.data),
    // Prompt 模板
    listPrompts: (params) => http.get('/api/admin/prompts', { params }).then((r) => r.data),
    createPrompt: (payload) => http.post('/api/admin/prompts', payload).then((r) => r.data),
    updatePrompt: (id, payload) => http.put(`/api/admin/prompts/${id}`, payload).then((r) => r.data),
    deletePrompt: (id) => http.delete(`/api/admin/prompts/${id}`).then((r) => r.data),
    // AI 调用日志
    listLogs: (params) => http.get('/api/admin/ai-logs', { params }).then((r) => r.data),
    logStats: () => http.get('/api/admin/ai-logs/stats').then((r) => r.data),
    deleteLog: (id) => http.delete(`/api/admin/ai-logs/${id}`).then((r) => r.data),
    // 用户信息管理
    listUsers: (params) => http.get('/api/admin/users', { params }).then((r) => r.data),
    setUserActive: (id, isActive) => http.put(`/api/admin/users/${id}/active`, { is_active: isActive }).then((r) => r.data),
};
// ---------- 用户个人模型配置（按 Token 隔离，优先于全局） ----------
export const userModelApi = {
    list: () => http.get('/api/user-models').then((r) => r.data),
    create: (payload) => http.post('/api/user-models', payload).then((r) => r.data),
    update: (id, payload) => http.put(`/api/user-models/${id}`, payload).then((r) => r.data),
    remove: (id) => http.delete(`/api/user-models/${id}`).then((r) => r.data),
    setDefault: (id) => http.post(`/api/user-models/${id}/default`).then((r) => r.data),
    clearKey: (id) => http
        .put(`/api/user-models/${id}`, { clear_api_key: true })
        .then((r) => r.data),
    test: (payload) => http.post('/api/user-models/test', payload).then((r) => r.data),
};
// ---------- 持久化聊天（第四阶段） ----------
export const chatApi = {
    listSessions: () => http.get('/api/chat/sessions').then((r) => r.data),
    createSession: (title) => http.post('/api/chat/sessions', { title: title ?? null }).then((r) => r.data),
    renameSession: (id, title) => http.patch(`/api/chat/sessions/${id}`, { title }).then((r) => r.data),
    deleteSession: (id) => http.delete(`/api/chat/sessions/${id}`).then((r) => r.data),
    listMessages: (sessionId) => http.get(`/api/chat/sessions/${sessionId}/messages`).then((r) => r.data),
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
    streamMessage(sessionId, content, onEvent) {
        const controller = new AbortController();
        const token = localStorage.getItem(TOKEN_KEY);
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
            body: JSON.stringify({ content }),
            signal: controller.signal,
        })
            .then(async (resp) => {
            if (resp.status === 401) {
                localStorage.removeItem(TOKEN_KEY);
                localStorage.removeItem(USER_KEY);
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
export function parseSseBuffer(buffer, onEvent) {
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
