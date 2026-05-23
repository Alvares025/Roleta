import os

# Workers: 2-4 por CPU — ideal para I/O bound (banco de dados)
workers     = int(os.environ.get("WEB_CONCURRENCY", 4))
worker_class = "gthread"      # threads por worker — lida bem com picos de acesso
threads     = 4               # 4 workers × 4 threads = 16 req simultâneas por processo
timeout     = 30
keepalive   = 5

# Logging
accesslog   = "-"
errorlog    = "-"
loglevel    = "info"

# Bind — Railway/Render definem a porta via env
bind = f"0.0.0.0:{os.environ.get('PORT', '5000')}"
