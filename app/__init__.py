import os
from flask import Flask
from flask_login import LoginManager
from .models import db, bcrypt, Teacher
from config import config

login_manager = LoginManager()

def create_app(config_name="default"):
    app = Flask(__name__)
    app.config.from_object(config[config_name])

    db.init_app(app)
    bcrypt.init_app(app)
    login_manager.init_app(app)

    login_manager.login_view             = "auth.login"
    login_manager.login_message          = "Please log in to access this page."
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id):
        return Teacher.query.get(int(user_id))

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    from .auth import auth as auth_blueprint
    app.register_blueprint(auth_blueprint, url_prefix="/auth")

    from .main import main as main_blueprint
    app.register_blueprint(main_blueprint)

    from .batches import batches as batches_blueprint
    app.register_blueprint(batches_blueprint)

    from .attendance import attendance as attendance_blueprint
    app.register_blueprint(attendance_blueprint)

    from .students import students as students_blueprint
    app.register_blueprint(students_blueprint)

    with app.app_context():
        db.create_all()

    return app