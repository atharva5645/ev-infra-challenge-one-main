import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const rootDir = path.dirname(fileURLToPath(import.meta.url))
const backendDir = path.join(rootDir, 'backend')
const frontendDir = path.join(rootDir, 'frontend')

const isWin = process.platform === 'win32'
const venvPython = isWin
  ? path.join(backendDir, '.venv', 'Scripts', 'python.exe')
  : path.join(backendDir, '.venv', 'bin', 'python')
const pythonBin = existsSync(venvPython) ? venvPython : isWin ? 'python' : 'python3'

const children = []
let shuttingDown = false

function shutdown(code = 0) {
  if (shuttingDown) return
  shuttingDown = true
  for (const child of children) {
    if (!child.killed) {
      child.kill('SIGTERM')
    }
  }
  setTimeout(() => process.exit(code), 300)
}

function startProcess(label, command, args, cwd) {
  const child = spawn(command, args, {
    cwd,
    stdio: 'inherit',
  })
  children.push(child)
  child.on('exit', (code) => {
    if (!shuttingDown && code !== 0 && code !== null) {
      console.error(`[${label}] exited with code ${code}`)
      shutdown(code)
    }
  })
  return child
}

process.on('SIGINT', () => shutdown(0))
process.on('SIGTERM', () => shutdown(0))

console.log('Starting EV Infra Map India (Backend + Frontend)...')
console.log('  Backend:  http://127.0.0.1:8001 (API docs: /docs)')
console.log('  Frontend: http://localhost:5173')

startProcess(
  'backend',
  pythonBin,
  ['-m', 'uvicorn', 'app.main:app', '--reload', '--host', '127.0.0.1', '--port', '8001'],
  backendDir
)

if (isWin) {
  startProcess('frontend', 'cmd.exe', ['/c', 'npm', 'run', 'dev'], frontendDir)
} else {
  startProcess('frontend', 'npm', ['run', 'dev'], frontendDir)
}
