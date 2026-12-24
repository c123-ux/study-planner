import axios from 'axios';
import { ElMessage } from 'element-plus';
// 桌面版由 desktop.py 提供静态文件 + 同源 /api，所以 baseURL 留空即可
export const TOKEN_KEY = 'sp_token';
export const USER_KEY = 'sp_user';
const http = axios.create({
    baseURL: '',
    timeout: 180000, // AI 生成计划/复盘可能比较慢
});
// 请求拦截：自动带上 JWT
http.interceptors.request.use((config) => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (token) {
        config.headers = config.headers ?? {};
        config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
});
// 响应拦截：把后端的 detail 统一成中文提示；401 自动踢回登录页
http.interceptors.response.use((resp) => resp, (error) => {
    const status = error.response?.status;
    const data = error.response?.data;
    let msg = '请求失败，请稍后再试';
    if (data?.detail) {
        if (typeof data.detail === 'string') {
            msg = data.detail;
        }
        else if (Array.isArray(data.detail)) {
            // Pydantic 校验错误：拼成人话
            msg = data.detail
                .map((d) => {
                const field = Array.isArray(d.loc) ? d.loc.slice(1).join('.') : '';
                return field ? `${field}：${d.msg}` : d.msg;
            })
                .join('；');
        }
    }
    else if (error.code === 'ECONNABORTED') {
        msg = '请求超时了，AI 那边可能比较慢，稍等再试一次';
    }
    else if (!error.response) {
        msg = '连不上后端服务，确认后端已经启动（127.0.0.1:8000）';
    }
    if (status === 401) {
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(USER_KEY);
        if (!location.hash.includes('/login')) {
            location.hash = '#/login';
        }
        msg = msg || '登录已过期，请重新登录';
    }
    ElMessage.closeAll();
    ElMessage.error(msg);
    return Promise.reject(new Error(msg));
});
export default http;
