"use strict";
var __importDefault = (this && this.__importDefault) || function (mod) {
    return (mod && mod.__esModule) ? mod : { "default": mod };
};
Object.defineProperty(exports, "__esModule", { value: true });
exports.USER_KEY = exports.TOKEN_KEY = void 0;
const axios_1 = __importDefault(require("axios"));
const element_plus_1 = require("element-plus");
// 桌面版由 desktop.py 提供静态文件 + 同源 /api，所以 baseURL 留空即可
exports.TOKEN_KEY = 'sp_token';
exports.USER_KEY = 'sp_user';
const http = axios_1.default.create({
    baseURL: '',
    timeout: 180000, // AI 生成计划/复盘可能比较慢
});
// 请求拦截：自动带上 JWT
http.interceptors.request.use((config) => {
    const token = sessionStorage.getItem(exports.TOKEN_KEY);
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
        sessionStorage.removeItem(exports.TOKEN_KEY);
        sessionStorage.removeItem(exports.USER_KEY);
        if (!location.hash.includes('/login')) {
            location.hash = '#/login';
        }
        msg = msg || '登录已过期，请重新登录';
    }
    element_plus_1.ElMessage.closeAll();
    element_plus_1.ElMessage.error(msg);
    return Promise.reject(new Error(msg));
});
exports.default = http;
