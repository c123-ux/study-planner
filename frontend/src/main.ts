import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  Calendar,
  ChatDotRound,
  Check,
  CircleCheck,
  Close,
  Collection,
  Compass,
  Cpu,
  DataBoard,
  DataLine,
  Delete,
  Document,
  Edit,
  Files,
  Flag,
  Folder,
  House,
  InfoFilled,
  List,
  Lock,
  MagicStick,
  Plus,
  Refresh,
  Search,
  Timer,
  Upload,
  UploadFilled,
  User,
} from '@element-plus/icons-vue'

import App from './App.vue'
import router from './router'
import './style.css'
import { useThemeStore } from './stores/theme'

const app = createApp(App)

// 按需注册：只注册模板里真正用到的图标（全量注册会白白拖大打包体积）。
// 用到新图标时在这里补一个 import 和注册即可。
const icons = {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  Calendar,
  ChatDotRound,
  Check,
  CircleCheck,
  Close,
  Collection,
  Compass,
  Cpu,
  DataBoard,
  DataLine,
  Delete,
  Document,
  Edit,
  Files,
  Flag,
  Folder,
  House,
  InfoFilled,
  List,
  Lock,
  MagicStick,
  Plus,
  Refresh,
  Search,
  Timer,
  Upload,
  UploadFilled,
  User,
}
for (const [key, comp] of Object.entries(icons)) {
  app.component(key, comp)
}

const pinia = createPinia()
app.use(pinia)
// 启动即应用上次选的外观主题（登录页和主界面共用）
useThemeStore(pinia).init()
app.use(router)
app.use(ElementPlus, { locale: zhCn })
app.mount('#app')
