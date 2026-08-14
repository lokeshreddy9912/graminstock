# GraminStock

Restructured Django project.

## Structure

```text
graminstock/
├── manage.py
├── config/
├── apps/
│   ├── accounts/
│   ├── geography/
│   ├── shops/
│   ├── products/
│   └── analytics/
├── templates/
├── static/
├── media/
├── database_schema/
├── .env.example
├── .gitignore
└── requirements.txt
```

## Environment setup

1. Create a virtual environment.
2. Install dependencies with `pip install -r requirements.txt`.
3. Copy `.env.example` to `.env`.
4. Put your MySQL username/password in `.env`.
5. Never commit `.env`.

The timezone is set to `Asia/Kolkata`.

## Run

```bash
python manage.py migrate
python manage.py runserver
```
