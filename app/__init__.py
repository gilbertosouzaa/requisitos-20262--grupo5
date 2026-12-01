import os
import shutil
from flask import Flask
from config import Config
from app.extensions import db, bcrypt, login_manager, csrf
from app.models import Usuario
from app.seed import (
    init_db_command,
    seed_command,
    criar_admin_command,
    seed_historico_command,
    limpar_ficticias_command,
    carregar_oficiais_command,
    build_demo_db_command,
)
from app.services.formatacao import formatar_enunciado

def create_app(config_class=Config):
    modo_vercel = bool(os.environ.get("VERCEL"))
    flask_kwargs = {}

    if modo_vercel:
        secret_key = os.environ.get("SECRET_KEY")
        if not secret_key:
            raise RuntimeError("Variável de ambiente SECRET_KEY é obrigatória no modo Vercel.")
        instance_path = os.environ.get("VERCEL_INSTANCE_DIR", "/tmp/instance")
        flask_kwargs["instance_path"] = instance_path

    app = Flask(__name__, **flask_kwargs)
    app.config.from_object(config_class)

    if modo_vercel:
        app.config["SECRET_KEY"] = os.environ["SECRET_KEY"]
        db_tmp = os.path.join(app.instance_path, "enade.db")
        if not os.path.exists(db_tmp):
            demo_dir = os.environ.get("VERCEL_DEMO_DIR") or os.path.abspath(
                os.path.join(os.path.dirname(__file__), "..", "demo", "instance")
            )
            if os.path.exists(demo_dir):
                shutil.copytree(demo_dir, app.instance_path, dirs_exist_ok=True)
        if not os.environ.get("DATABASE_URL"):
            app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{db_tmp}"

    # Garante que a pasta instance exista para o SQLite
    os.makedirs(app.instance_path, exist_ok=True)

    # Inicializa extensões
    db.init_app(app)
    bcrypt.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    # Configurações do Flask-Login
    login_manager.login_view = 'auth.login'
    login_manager.login_message = 'Faça login para acessar esta página.'
    login_manager.login_message_category = 'aviso'

    @login_manager.user_loader
    def load_user(user_id):
        db.session.expire_all()
        usuario = db.session.get(Usuario, int(user_id))
        if usuario and not usuario.is_active:
            return None
        return usuario

    @app.before_request
    def verificar_usuario_ativo():
        from flask_login import current_user, logout_user
        if current_user.is_authenticated and not current_user.is_active:
            logout_user()

    # Registra Blueprints
    from app.auth import auth_bp
    from app.main import main_bp
    from app.admin import admin_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(admin_bp)

    # Registra filtro Jinja
    app.jinja_env.filters['formatar_enunciado'] = formatar_enunciado

    # Context processor global
    @app.context_processor
    def inject_modo_vercel():
        return {"modo_vercel": modo_vercel}

    # Registra comandos CLI
    app.cli.add_command(init_db_command)
    app.cli.add_command(seed_command)
    app.cli.add_command(criar_admin_command)
    app.cli.add_command(seed_historico_command)
    app.cli.add_command(limpar_ficticias_command)
    app.cli.add_command(carregar_oficiais_command)
    app.cli.add_command(build_demo_db_command)

    return app
