<script setup lang="ts">
import { onLaunch } from '@dcloudio/uni-app'

// 启动页为 pages/index/index，登录态与角色分流统一在首页 onLoad 里处理，
// 不在 onLaunch 里 reLaunch，避免首屏渲染未完成时触发渲染层报错。
onLaunch(() => {
  // 预留生命周期
})
</script>

<style>
/* ---------- 外观主题（与桌面端同一套 10 个配色） ----------
   page 上是默认「暖纸」；页面根节点绑定 .t-<主题id> 后其内部全部改用主题变量。 */
page { --bg: #F5F1E8; --paper: #FFFDF8; --paper-sink: #EDE6D6; --paper-warm: #FFFCF4; --soft: #F5EFE3; --line: #E0D7C4; --line-soft: #E9E1D1; --line-faint: #F0EADF; --rule-soft: #D9CFB9; --ink: #3D3428; --t2: #8B7F6B; --t3: #A1967F; --accent: #8B6F47; --accent-soft: #EFE6D4; --accent-5: #C4AB88; --accent-7: #DFCFB4; --danger: #9E5B4E; --dot-done: #4A6B5A; --done-wash: #EAF0EA; --done-line: #C6D6C9; --dot-todo: #A8703C; --placeholder: #B4A992; --row-current: #FBF7EC; --danger-soft: #FBF0ED; --danger-line: #E6CFC8; background-color: var(--bg); }
.t-ink-green { --bg: #EFF4EE; --paper: #FCFDFB; --paper-sink: #E4EDE4; --paper-warm: #F5FAF4; --soft: #E9F2EA; --line: #D5E1D4; --line-soft: #E2EBE1; --line-faint: #ECF2EB; --rule-soft: #C8D7C3; --ink: #26382C; --t2: #5F7564; --t3: #85987C; --accent: #2F6B4B; --accent-soft: #DCEADB; --accent-5: #8FB89F; --accent-7: #BFD7C4; --danger: #9E5B4E; --dot-done: #2F6B4B; --done-wash: #E1EEE2; --done-line: #B4CDB7; --dot-todo: #B07A2E; --placeholder: #9DAD97; --row-current: #EDF5EC; --danger-soft: #FBF0ED; --danger-line: #E6CFC8; background-color: var(--bg); }
.t-sea-navy { --bg: #EEF1F7; --paper: #FDFDFF; --paper-sink: #E2E8F3; --paper-warm: #F7F9FD; --soft: #E8EDF6; --line: #D2DAE8; --line-soft: #E0E6F0; --line-faint: #EBEFF6; --rule-soft: #C5CFDF; --ink: #1E2A42; --t2: #56647E; --t3: #7D8AA1; --accent: #27477E; --accent-soft: #DCE4F1; --accent-5: #8AA0C1; --accent-7: #BCC9DE; --danger: #9E5B4E; --dot-done: #3F6A74; --done-wash: #E3EDEA; --done-line: #B5CBC8; --dot-todo: #A8703C; --placeholder: #98A3B5; --row-current: #EFF3FA; --danger-soft: #FBF0ED; --danger-line: #E6CFC8; background-color: var(--bg); }
.t-terracotta { --bg: #F6F0EB; --paper: #FFFDFB; --paper-sink: #EFE3DA; --paper-warm: #FDF8F4; --soft: #F7E9E1; --line: #E3D4C7; --line-soft: #EDE1D6; --line-faint: #F3EAE2; --rule-soft: #D8C4B4; --ink: #3A2A22; --t2: #7E6356; --t3: #9C8476; --accent: #A4553A; --accent-soft: #F0DDD2; --accent-5: #D29A85; --accent-7: #E5C4B5; --danger: #9E5B4E; --dot-done: #4A6B5A; --done-wash: #EAF0EA; --done-line: #C6D6C9; --dot-todo: #B07A2E; --placeholder: #AC9585; --row-current: #F8EFE8; --danger-soft: #FBF0ED; --danger-line: #E6CFC8; background-color: var(--bg); }
.t-grey-lilac { --bg: #F2F0F6; --paper: #FEFDFF; --paper-sink: #E9E5F0; --paper-warm: #F9F7FC; --soft: #EFEBF5; --line: #DCD6E6; --line-soft: #E8E3EF; --line-faint: #F0ECF5; --rule-soft: #CFC7DA; --ink: #2E2738; --t2: #6B6178; --t3: #918799; --accent: #5D4B7A; --accent-soft: #E5DEF0; --accent-5: #A697BA; --accent-7: #CBC1D9; --danger: #9E5B4E; --dot-done: #4A6B5A; --done-wash: #EAF0EA; --done-line: #C6D6C9; --dot-todo: #A8703C; --placeholder: #A79EB0; --row-current: #F2EEF8; --danger-soft: #FBF0ED; --danger-line: #E6CFC8; background-color: var(--bg); }
.t-mono { --bg: #F4F4F3; --paper: #FFFFFF; --paper-sink: #ECECEA; --paper-warm: #FAFAF9; --soft: #EAEAE7; --line: #DEDEDB; --line-soft: #E9E9E6; --line-faint: #F1F1EF; --rule-soft: #D0D0CB; --ink: #1C1C1A; --t2: #5C5C58; --t3: #86867F; --accent: #2B2B28; --accent-soft: #E8E8E4; --accent-5: #8F8F8B; --accent-7: #C2C2BE; --danger: #9E5B4E; --dot-done: #4A6B5A; --done-wash: #EAF0EA; --done-line: #C6D6C9; --dot-todo: #A8703C; --placeholder: #A3A39C; --row-current: #F0F0EE; --danger-soft: #FBF0ED; --danger-line: #E6CFC8; background-color: var(--bg); }
.t-celadon { --bg: #EEF5F2; --paper: #FDFFFE; --paper-sink: #E0EDE7; --paper-warm: #F6FBF8; --soft: #E8F2ED; --line: #D0E0D9; --line-soft: #DFEBE5; --line-faint: #EBF2EE; --rule-soft: #C4D6CC; --ink: #20332C; --t2: #5A7068; --t3: #81968D; --accent: #2E6B5A; --accent-soft: #D8E9E2; --accent-5: #8AB4A5; --accent-7: #BCD6CB; --danger: #9E5B4E; --dot-done: #2E6B5A; --done-wash: #E0EFE7; --done-line: #B2CDBF; --dot-todo: #B07A2E; --placeholder: #94A89E; --row-current: #EDF6F1; --danger-soft: #FBF0ED; --danger-line: #E6CFC8; background-color: var(--bg); }
.t-cocoa { --bg: #F5EEE4; --paper: #FFFDF9; --paper-sink: #EBDDCA; --paper-warm: #FCF8F1; --soft: #F3EADF; --line: #E0D1BC; --line-soft: #EBDFCE; --line-faint: #F2E9DC; --rule-soft: #D6C3AB; --ink: #372A1E; --t2: #7A6552; --t3: #9A8672; --accent: #7A5533; --accent-soft: #EBDCC8; --accent-5: #B99A78; --accent-7: #D8C3AA; --danger: #9E5B4E; --dot-done: #4A6B5A; --done-wash: #EAF0EA; --done-line: #C6D6C9; --dot-todo: #A8703C; --placeholder: #A99580; --row-current: #F6EFE3; --danger-soft: #FBF0ED; --danger-line: #E6CFC8; background-color: var(--bg); }
.t-rose { --bg: #F7F0F1; --paper: #FFFDFD; --paper-sink: #F0E2E5; --paper-warm: #FDF8F9; --soft: #F6E8EB; --line: #E5D4D7; --line-soft: #EEE1E3; --line-faint: #F4EBEC; --rule-soft: #D8C3C8; --ink: #3A262B; --t2: #7E5C64; --t3: #9C7E85; --accent: #98525F; --accent-soft: #F0DDE1; --accent-5: #CB94A0; --accent-7: #E0C0C7; --danger: #9E5B4E; --dot-done: #4A6B5A; --done-wash: #EAF0EA; --done-line: #C6D6C9; --dot-todo: #A8703C; --placeholder: #AC949A; --row-current: #F8EEF0; --danger-soft: #FBF0ED; --danger-line: #E6CFC8; background-color: var(--bg); }
.t-midnight { --bg: #14171C; --paper: #1B1F26; --paper-sink: #242A33; --paper-warm: #20252D; --soft: #2A2721; --line: #2C333E; --line-soft: #232932; --line-faint: #1E232B; --rule-soft: #353C46; --ink: #E8E4D9; --t2: #9BA1AA; --t3: #6E7580; --accent: #C9A15B; --accent-soft: #33302A; --accent-5: #8A7144; --accent-7: #5C5138; --danger: #D07A6B; --dot-done: #7FAE8F; --done-wash: #22302A; --done-line: #35503F; --dot-todo: #D8A45A; --placeholder: #5F6670; --row-current: #262B33; --danger-soft: #3A2626; --danger-line: #5A3A36; background-color: var(--bg); }

page {
  background: var(--bg);
  color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', sans-serif;
  font-size: 28rpx;
  line-height: 1.5;
}
view, text, input, button, scroll-view {
  box-sizing: border-box;
}
button::after {
  border: none;
}
.rv-br { height: 16rpx; }
</style>


