import os

from flask import Flask, render_template

from .config import Config
from .extensions import csrf, db


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.instance_path, exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)

    from . import models  # noqa: F401  (register models before create_all)
    from .admin import bp as admin_bp
    from .attendance import bp as attendance_bp
    from .auth import bp as auth_bp
    from .classroom import bp as classroom_bp
    from .main import bp as main_bp
    from .reports import bp as reports_bp

    for blueprint in (
        auth_bp,
        main_bp,
        admin_bp,
        attendance_bp,
        classroom_bp,
        reports_bp,
    ):
        app.register_blueprint(blueprint)

    from .recognition import FaceRecognizer

    app.extensions["recognizer"] = FaceRecognizer(app)

    with app.app_context():
        db.create_all()
        from sqlalchemy import inspect, text

        user_columns = {col["name"] for col in inspect(db.engine).get_columns("users")}
        if "bio" not in user_columns:
            db.session.execute(text("ALTER TABLE users ADD COLUMN bio VARCHAR(500)"))
            db.session.commit()

    from .utils import get_current_user

    @app.context_processor
    def inject_globals():
        return {"current_user": get_current_user()}

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("error.html", code=403, message="You do not have access to this page."), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", code=404, message="The page or record was not found."), 404

    from .commands import register_cli

    register_cli(app)
    return app
