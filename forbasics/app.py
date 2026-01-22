from flask import Flask, render_template, request, session, redirect, url_for, flash
import json, random, os, re
from datetime import datetime
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import pdfkit
import google.generativeai as genai
from dotenv import load_dotenv

# --- Load ENV & Gemini ---
load_dotenv()
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
gemini_model = genai.GenerativeModel("gemini-2.0-flash-exp")  # yoki gemini-1.5-flash

# --- Flask App ---
app = Flask(__name__)
app.secret_key = "testprep2026_ultra_secure_2025"

# --- PDF Config (Windows) ---
try:
    pdfkit_config = pdfkit.configuration(wkhtmltopdf='C:/Program Files/wkhtmltopdf/bin/wkhtmltopdf.exe')
except:
    pdfkit_config = None

# --- DB ---
def get_db_connection():
    return sqlite3.connect('users.db', check_same_thread=False)

def init_db():
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users 
                 (id INTEGER PRIMARY KEY, name TEXT, email TEXT UNIQUE, password TEXT, role TEXT DEFAULT 'user')''')
    c.execute('''CREATE TABLE IF NOT EXISTS progress
                 (id INTEGER PRIMARY KEY, user_id INTEGER, date TEXT, subject TEXT, correct INTEGER, total INTEGER)''')
    c.execute('''CREATE TABLE IF NOT EXISTS questions_db
                 (id INTEGER PRIMARY KEY, subject TEXT, question_text TEXT,
                  option_a TEXT, option_b TEXT, option_c TEXT, option_d TEXT, correct_answer TEXT)''')
    # Default admin
    c.execute("SELECT * FROM users WHERE email=?", ('admin@forbasics.uz',))
    if not c.fetchone():
        c.execute("INSERT INTO users (name,email,password,role) VALUES (?,?,?,?)",
                  ('Admin', 'admin@forbasics.uz', generate_password_hash('Admin2025!'), 'admin'))
    conn.commit()
    conn.close()

# --- Subjects & JSON Questions ---
SUBJECTS = ['math', 'physics', 'english', 'uzbek']
QUESTIONS = {}
os.makedirs('data', exist_ok=True)
for subj in SUBJECTS:
    path = f'data/{subj}.json'
    QUESTIONS[subj] = json.load(open(path, 'r', encoding='utf-8')) if os.path.exists(path) else []

# --- Decorators ---
def login_required(f):
    @wraps(f)
    def dec(*args, **kwargs):
        if 'user_id' not in session:
            flash("Iltimos, avval tizimga kiring.", "warning")
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return dec

def admin_required(f):
    @wraps(f)
    def dec(*args, **kwargs):
        if session.get('role') != 'admin':
            flash("Faqat admin uchun!", "danger")
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return dec

# --- Gemini Parser ---
def parse_gemini_quiz(text):
    questions = []
    current = None
    options = []
    correct = None

    for line in text.strip().split('\n'):
        line = line.strip()
        if not line: continue

        # Yangi savol boshlanishi
        if re.match(r'^(Question\s*)?(\d+[\.\)])|^\d+\.', line, re.I):
            if current and options:
                questions.append({"q": current, "options": options, "answer": correct or options[-1]})
            current = re.sub(r'^(Question\s*)?\d+[\.\)]\s*', '', line, flags=re.I)
            options = []
            correct = None

        # Variant
        elif re.match(r'^[A-D][\.\)\s]', line):
            opt = re.sub(r'^[A-D][\.\)\s]+\s*', '', line)
            options.append(opt)
            if any(x in line.lower() for x in ['correct', '→', '**', 'javob', 'answer']):
                correct = opt

        # Alohida javob
        elif 'answer' in line.lower() or 'javob' in line.lower():
            m = re.search(r'[A-D]', line, re.I)
            if m and options:
                idx = ord(m.group().upper()) - ord('A')
                if 0 <= idx < len(options):
                    correct = options[idx]

    if current and options:
        questions.append({"q": current, "options": options, "answer": correct or options[-1]})

    return questions[:10]

# --- Routes ---
@app.route('/')
@login_required
def index(): return redirect(url_for('dashboard'))

@app.route('/dashboard')
@login_required
def dashboard():
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT date, correct, total FROM progress WHERE user_id=? ORDER BY date DESC LIMIT 10", (session['user_id'],))
    rows = c.fetchall()
    conn.close()
    scores = [round(r[1]/r[2]*100, 1) if r[2] else 0 for r in rows]
    stats = {
        'total_tests': len(rows),
        'avg_score': round(sum(scores)/len(scores), 1) if scores else 0,
        'best_score': max(scores) if scores else 0
    }
    return render_template('dashboard.html', username=session['username'], stats=stats,
                           dates=json.dumps([r[0] for r in rows]), scores=json.dumps(scores),
                           is_admin=session.get('role')=='admin')

@app.route('/register', methods=['GET','POST'])
def register():
    if request.method == 'POST':
        name, email, pwd = request.form['name'].strip(), request.form['email'].lower().strip(), request.form['password']
        if len(pwd) < 6:
            flash("Parol kamida 6 belgi bo‘lishi kerak!", "danger")
            return redirect(url_for('register'))
        conn = get_db_connection()
        c = conn.cursor()
        try:
            c.execute("INSERT INTO users (name,email,password) VALUES (?,?,?)",
                      (name, email, generate_password_hash(pwd)))
            conn.commit()
            flash("Ro‘yxatdan o‘tish muvaffaqiyatli!", "success")
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash("Bu email allaqachon band!", "danger")
        finally:
            conn.close()
    return render_template('register.html')

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        email, pwd = request.form['email'].lower().strip(), request.form['password']
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("SELECT id,name,password,role FROM users WHERE email=?", (email,))
        user = c.fetchone()
        conn.close()
        if user and check_password_hash(user[2], pwd):
            session.update({'user_id': user[0], 'username': user[1], 'role': user[3] or 'user'})
            flash(f"Xush kelibsiz, {user[1]}!", "success")
            return redirect(url_for('dashboard'))
        flash("Noto‘g‘ri login yoki parol!", "danger")
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/subjects')
@login_required
def subjects():
    return render_template('subjects.html', username=session['username'], subjects=SUBJECTS)

# --- Tayyor testlar ---
@app.route('/quiz/ready')
@login_required
def quiz_ready():
    subject = request.args.get('subject', 'all')
    all_q = []
    if subject == 'all':
        for s in SUBJECTS:
            all_q.extend(QUESTIONS.get(s, []))
        subj_name = "Aralash"
    else:
        all_q = QUESTIONS.get(subject, [])
        subj_name = subject.title()

    # DB savollar
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT question_text,option_a,option_b,option_c,option_d,correct_answer FROM questions_db" + 
              ("" if subject=='all' else " WHERE subject=?"), (() if subject=='all' else (subject,)))
    for row in c.fetchall():
        all_q.append({
            'q': row[0],
            'options': [row[1], row[2], row[3], row[4]],
            'answer': row[5]
        })
    conn.close()

    if not all_q:
        flash("Bu fandan savol topilmadi!", "warning")
        return redirect(url_for('subjects'))

    random.shuffle(all_q)
    selected = all_q[:10]
    for i, q in enumerate(selected):
        q['index'] = i

    session['quiz'] = selected
    session['subject'] = subj_name
    session['answers'] = {}
    return render_template('quiz.html', questions=selected, subject=subj_name)

# --- AI Test ---
@app.route('/quiz/ai', methods=['GET','POST'])
@login_required
def ai_quiz():
    if request.method == 'POST':
        prompt = request.form.get('prompt', '').strip()
        if not prompt:
            flash("Mavzu kiriting!", "warning")
            return redirect(url_for('ai_quiz'))

        try:
            # Gemini’dan juda aniq format so‘raymiz
            response = gemini_model.generate_content(f"""
{prompt}

Faqat 5 ta savol yarating. Har bir savolni quyidagi formatda bering:

SAVOL: [savol matni]
A) [variant 1]
B) [variant 2]
C) [variant 3]
D) [variant 4]
JAVOB: [A, B, C yoki D]

Boshqa hech narsa yozmang. Faqat shu formatda 5 ta savol.
""")

            raw = response.text.strip()
            print("\n=== AI JAVOBI ===\n", raw, "\n=== TUGADI ===\n")  # Terminalda ko‘rish uchun

            # Yangi ishonchli parser
            questions = []
            for block in raw.split('SAVOL:')[1:]:
                lines = [l.strip() for l in block.split('\n') if l.strip()]
                if len(lines) < 6: continue

                q_text = lines[0]
                opts = [lines[1][3:], lines[2][3:], lines[3][3:], lines[4][3:]]
                answer_line = lines[5]
                answer = answer_line.replace('JAVOB:', '').strip()

                questions.append({
                    "q": q_text,
                    "options": opts,
                    "answer": answer,
                    "index": len(questions)
                })

            if len(questions) == 0:
                flash("AI savol yarata olmadi. Yana urinib ko‘ring.", "danger")
                return redirect(url_for('ai_quiz'))

            # Session’ga saqlash
            session['quiz'] = questions
            session['subject'] = f"AI Test: {prompt[:25]}..."
            session['quiz_source'] = 'ai'

            # To‘g‘ridan-to‘g‘ri quiz sahifasiga
            return redirect(url_for('take_quiz'))

        except Exception as e:
            flash(f"AI xizmati xatosi: {str(e)}", "danger")
            return redirect(url_for('ai_quiz'))

    return render_template('ai_quiz.html')

# --- Bitta universal quiz sahifasi ---
@app.route('/quiz/take')
@login_required
def take_quiz():
    quiz = session.get('quiz')
    if not quiz or len(quiz) == 0:
        flash("Test topilmadi yoki muddati tugagan!", "danger")
        return redirect(url_for('subjects'))
    
    return render_template('quiz.html', 
                           questions=quiz, 
                           subject=session.get('subject', 'Test'),
                           username=session['username'])

# --- Javob tekshirish ---
@app.route('/quiz/submit', methods=['POST'])
@login_required
def submit_quiz():
    quiz = session.get('quiz')
    if not quiz:
        return redirect(url_for('subjects'))

    correct = 0
    details = []

    for i, q in enumerate(quiz):
        user_ans_val = request.form.get(f"q{i}") 
        real_ans_val = q.get('answer')           
        user_ans_text = user_ans_val if user_ans_val else "Javob yo‘q"

        is_correct = (user_ans_val == real_ans_val) if user_ans_val and real_ans_val else False
        if is_correct:
            correct += 1
            
        details.append({
            "question": q['q'], 
            "user": user_ans_text, 
            "correct": real_ans_val, 
            "is_correct": is_correct,
            # MUHIM: Savol ma'lumotlarida 'explanation' mavjudligini ta'minlang
            "explanation": q.get('explanation', 'Izoh bazada mavjud emas.') 
        })

    # ... Progress saqlash mantig'i ...

    # ... AI logic (Study Plan/Feedback) mantig'i, 'plan_text' va 'feedback_text' ni o'rnatish ...
    
    plan_text = "AI Study Plan tayyor." # Agar AI funksiyasini qo'shsangiz
    feedback_text = "AI tahlili tayyor." # Agar AI funksiyasini qo'shsangiz

    session['last_result'] = {
        # ... boshqa ma'lumotlar ...
        "details": details, # <<< Bu kalit nomini 'results' emas, 'details' deb yuborish kerak.
        "plan": plan_text,
        "ai_feedback": feedback_text
    }

    return render_template('result.html', **session['last_result'], username=session['username'])

# --- PDF Export ---
@app.route('/export-pdf')
@login_required
def export_pdf():
    if not pdfkit_config:
        flash("PDF generatsiya o‘chirilgan.", "danger")
        return redirect(url_for('subjects'))
    data = session.get('last_result')
    if not data:
        flash("Natija topilmadi!", "danger")
        return redirect(url_for('subjects'))
    html = render_template('result_pdf.html', **data)
    pdf = pdfkit.from_string(html, False, configuration=pdfkit_config)
    response = app.response_class(pdf, mimetype='application/pdf')
    response.headers['Content-Disposition'] = 'attachment; filename=quiz_result.pdf'
    return response

# --- Admin Routes (o‘zgarmadi, qisqartirdim) ---
@app.route('/admin')
@login_required
@admin_required
def admin_dashboard():
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM users"); users = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM questions_db"); qcount = c.fetchone()[0]
    conn.close()
    return render_template('admin_dashboard.html', users_count=users, questions_count=qcount)

# Qolgan admin route’lar (add/edit/delete) oldingi kodingiz bilan bir xil qoldirilishi mumkin

# --- Run ---
if __name__ == '__main__':
    init_db()
    app.run(debug=False, host='0.0.0.0', port=5000)