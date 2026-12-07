"""Automated Daily Report Bot: local CSV analytics, PDF/HTML/CSV, optional SMTP."""
import csv
import html
import json
import os
import sqlite3
import smtplib
import ssl
import sys
import threading
import traceback
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from pathlib import Path
from tkinter import Tk, StringVar, BooleanVar, filedialog, messagebox, ttk, Text, END
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

ROOT = Path.home() / '.daily_report_bot'
ROOT.mkdir(parents=True, exist_ok=True)
DB = ROOT / 'history.sqlite3'
CONFIG = ROOT / 'settings.json'
FIELDS = ['date', 'category', 'description', 'type', 'amount']
SAMPLE = [
    ['2026-11-12','Services','Website design','income','1200.00'],
    ['2026-11-12','Services','Consulting','income','350.00'],
    ['2026-11-12','Operations','Hosting','expense','80.00'],
    ['2026-11-12','Marketing','Advertising','expense','125.00'],
    ['2026-11-13','Services','Shopify development','income','1800.00'],
    ['2026-11-13','Services','SEO retainer','income','450.00'],
    ['2026-11-13','Operations','Software','expense','95.00'],
    ['2026-11-13','Marketing','Advertising','expense','160.00'],
]

def init_db():
    with sqlite3.connect(DB) as con:
        con.execute('CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, created_at TEXT, report_date TEXT, revenue TEXT, expenses TEXT, profit TEXT, pdf_path TEXT, status TEXT, detail TEXT)')

def load_config():
    defaults = {'csv_path':'', 'output_dir':str(ROOT/'reports'), 'report_time':'08:00', 'email_enabled':False, 'recipient':'', 'currency':'USD'}
    try:
        saved = json.loads(CONFIG.read_text(encoding='utf-8'))
        defaults.update({k:v for k,v in saved.items() if k in defaults})
    except (OSError, ValueError):
        pass
    return defaults

def parse_rows(path):
    rows = []
    with open(path, newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not {'date','type','amount'}.issubset(set(reader.fieldnames)):
            raise ValueError('CSV must contain date, type, and amount columns')
        for line, raw in enumerate(reader, 2):
            try:
                d = date.fromisoformat(raw['date'].strip())
                kind = raw['type'].strip().lower()
                if kind not in ('income', 'expense'):
                    raise ValueError('type must be income or expense')
                amount = Decimal(raw['amount'].strip())
                if not amount.is_finite() or amount < 0:
                    raise ValueError('amount must be a nonnegative finite number')
                rows.append({'date':d, 'type':kind, 'amount':amount, 'category':raw.get('category','') or 'Other', 'description':raw.get('description','')})
            except (ValueError, InvalidOperation, AttributeError) as exc:
                raise ValueError(f'Invalid row {line}: {exc}') from exc
    return rows

def calculate(rows, day):
    today = [r for r in rows if r['date'] == day]
    previous = [r for r in rows if r['date'] == day-timedelta(days=1)]
    def totals(items):
        income = sum((r['amount'] for r in items if r['type']=='income'), Decimal(0))
        expenses = sum((r['amount'] for r in items if r['type']=='expense'), Decimal(0))
        return income, expenses
    revenue, expenses = totals(today)
    prior_revenue, prior_expenses = totals(previous)
    categories = defaultdict(lambda: Decimal(0))
    for r in today:
        categories[(r['type'], r['category'])] += r['amount']
    return {'day':day.isoformat(), 'revenue':revenue, 'expenses':expenses, 'profit':revenue-expenses,
            'previous_revenue':prior_revenue, 'previous_expenses':prior_expenses,
            'count':len(today), 'categories':sorted(categories.items()), 'rows':today}

def money(v, currency):
    return f'{currency} {v:,.2f}'

def create_reports(data, out_dir, currency):
    folder = Path(out_dir).expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    stem = f'daily_report_{data["day"]}'
    pdf_path, html_path, csv_path = (folder/(stem+ext) for ext in ('.pdf','.html','.csv'))
    lines = [['Type','Category','Amount']] + [[kind, cat, money(amount,currency)] for (kind,cat),amount in data['categories']]
    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(str(pdf_path), pagesize=A4, rightMargin=42,leftMargin=42,topMargin=42,bottomMargin=42)
    story = [Paragraph('DAILY BUSINESS REPORT',styles['Title']),Paragraph(f'Date: {data["day"]}',styles['Normal']),Spacer(1,18)]
    for title,key in [('Revenue','revenue'),('Expenses','expenses'),('Net Profit','profit')]:
        story.append(Paragraph(f'<b>{title}:</b> {money(data[key],currency)}',styles['Normal']))
        story.append(Spacer(1,8))
    story += [Paragraph(f'Transactions: {data["count"]}',styles['Normal']),Spacer(1,18),Paragraph('Category breakdown',styles['Heading2'])]
    table = Table(lines,repeatRows=1,colWidths=[100,220,150])
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#0b3567')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#eef5ff')]),('GRID',(0,0),(-1,-1),.3,colors.lightgrey),('BOTTOMPADDING',(0,0),(-1,-1),9),('TOPPADDING',(0,0),(-1,-1),9)]))
    story.append(table)
    doc.build(story)
    trs = ''.join('<tr>'+''.join(f'<td>{html.escape(str(x))}</td>' for x in row)+'</tr>' for row in lines)
    html_path.write_text(f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Daily Report {data['day']}</title><style>body{{font-family:system-ui;margin:3rem auto;max-width:850px;color:#14253b;padding:0 1rem}}h1{{color:#123f80}}.metrics{{display:flex;gap:1rem;flex-wrap:wrap}}.metric{{padding:1.3rem;background:#eaf3ff;border-radius:12px;flex:1}}table{{border-collapse:collapse;width:100%;margin-top:1rem}}td{{border-bottom:1px solid #ddd;padding:.8rem}}tr:first-child{{background:#123f80;color:white;font-weight:bold}}</style></head><body><h1>Daily Business Report</h1><p>{data['day']}</p><div class="metrics"><div class="metric">Revenue<br><strong>{money(data['revenue'],currency)}</strong></div><div class="metric">Expenses<br><strong>{money(data['expenses'],currency)}</strong></div><div class="metric">Profit<br><strong>{money(data['profit'],currency)}</strong></div></div><h2>Category breakdown</h2><table>{trs}</table><p>Transactions: {data['count']}</p></body></html>''',encoding='utf-8')
    with open(csv_path,'w',newline='',encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['date','type','category','description','amount'])
        for row in data['rows']:
            writer.writerow([row['date'],row['type'],row['category'],row['description'],row['amount']])
    return pdf_path, html_path, csv_path

def send_email(pdf_path, recipient, day):
    host = os.environ.get('REPORT_SMTP_HOST','')
    user = os.environ.get('REPORT_SMTP_USER','')
    password = os.environ.get('REPORT_SMTP_PASSWORD','')
    port = int(os.environ.get('REPORT_SMTP_PORT','587'))
    if not all((host,user,password,recipient)):
        raise ValueError('Set REPORT_SMTP_HOST, REPORT_SMTP_USER, REPORT_SMTP_PASSWORD and recipient')
    msg = EmailMessage()
    msg['From'] = user
    msg['To'] = recipient
    msg['Subject'] = f'Daily Business Report — {day}'
    msg.set_content('Attached is the generated daily business report.')
    msg.add_attachment(Path(pdf_path).read_bytes(),maintype='application',subtype='pdf',filename=Path(pdf_path).name)
    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host,port,timeout=20,context=context) as smtp:
            smtp.login(user,password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(host,port,timeout=20) as smtp:
            smtp.starttls(context=context)
            smtp.login(user,password)
            smtp.send_message(msg)

def run_report(config, day):
    init_db()
    status, detail, pdf = 'SUCCESS', '', ''
    revenue = expenses = profit = Decimal(0)
    try:
        rows = parse_rows(config['csv_path'])
        data = calculate(rows,day)
        revenue, expenses, profit = data['revenue'],data['expenses'],data['profit']
        pdf_path, _, _ = create_reports(data,config['output_dir'],config['currency'])
        pdf = str(pdf_path)
        if config.get('email_enabled'):
            send_email(pdf,config['recipient'],day.isoformat())
        detail = f'Generated report for {day}'
    except Exception as exc:
        status, detail = 'FAILED', str(exc)
    with sqlite3.connect(DB) as con:
        con.execute('INSERT INTO runs (created_at,report_date,revenue,expenses,profit,pdf_path,status,detail) VALUES (?,?,?,?,?,?,?,?)',
                    (datetime.now().isoformat(timespec='seconds'),day.isoformat(),str(revenue),str(expenses),str(profit),pdf,status,detail))
    return status, detail, pdf

class App:
    def __init__(self, root):
        self.root = root
        self.root.title('Automated Daily Report Bot — Python Project 030')
        self.root.geometry('1080x730')
        self.root.minsize(850,600)
        self.config = load_config()
        self.csv_var = StringVar(value=self.config['csv_path'])
        self.out_var = StringVar(value=self.config['output_dir'])
        self.time_var = StringVar(value=self.config['report_time'])
        self.currency_var = StringVar(value=self.config['currency'])
        self.recipient_var = StringVar(value=self.config['recipient'])
        self.email_var = BooleanVar(value=self.config['email_enabled'])
        self.status_var = StringVar(value='Scheduler stopped')
        self.running = False
        self.busy = False
        self.last_run = None
        self.build()
        self.refresh_history()
        self.root.after(15000,self.tick)
    def build(self):
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('TFrame',background='#f2f6fb')
        style.configure('TLabel',background='#f2f6fb',foreground='#14253b',font=('Arial',10))
        style.configure('Header.TLabel',font=('Arial',20,'bold'),foreground='#0b3567')
        style.configure('TButton',padding=7)
        style.configure('Treeview',rowheight=27)
        main = ttk.Frame(self.root,padding=20)
        main.pack(fill='both',expand=True)
        ttk.Label(main,text='AUTOMATED DAILY REPORT BOT',style='Header.TLabel').pack(anchor='w')
        ttk.Label(main,text='CSV analytics • Daily scheduling • PDF, HTML & CSV • Optional email').pack(anchor='w',pady=(0,15))
        settings = ttk.LabelFrame(main,text='Report configuration',padding=12)
        settings.pack(fill='x')
        settings.columnconfigure(1,weight=1)
        ttk.Label(settings,text='Source CSV').grid(row=0,column=0,sticky='w',pady=5)
        ttk.Entry(settings,textvariable=self.csv_var).grid(row=0,column=1,sticky='ew',padx=8)
        ttk.Button(settings,text='Browse',command=self.pick_csv).grid(row=0,column=2)
        ttk.Label(settings,text='Output folder').grid(row=1,column=0,sticky='w',pady=5)
        ttk.Entry(settings,textvariable=self.out_var).grid(row=1,column=1,sticky='ew',padx=8)
        ttk.Button(settings,text='Browse',command=self.pick_out).grid(row=1,column=2)
        ttk.Label(settings,text='Daily run (HH:MM)').grid(row=2,column=0,sticky='w',pady=5)
        line = ttk.Frame(settings)
        line.grid(row=2,column=1,sticky='w')
        ttk.Entry(line,textvariable=self.time_var,width=10).pack(side='left',padx=(0,14))
        ttk.Label(line,text='Currency').pack(side='left')
        ttk.Combobox(line,textvariable=self.currency_var,values=['USD','EUR','GBP','MYR','BDT','INR'],width=8,state='readonly').pack(side='left',padx=8)
        ttk.Checkbutton(settings,text='Send report via SMTP',variable=self.email_var).grid(row=3,column=0,sticky='w',pady=5)
        ttk.Entry(settings,textvariable=self.recipient_var).grid(row=3,column=1,sticky='ew',padx=8)
        ttk.Label(settings,text='Recipient email (SMTP credentials via environment variables)').grid(row=4,column=1,sticky='w')
        actions = ttk.Frame(main)
        actions.pack(fill='x',pady=12)
        for title, callback in [('Save Settings',self.save),('Run Now',self.run_now),('Start Scheduler',self.start),('Stop Scheduler',self.stop),('Create Sample CSV',self.sample),('Refresh History',self.refresh_history)]:
            ttk.Button(actions,text=title,command=callback).pack(side='left',padx=(0,6))
        ttk.Label(main,textvariable=self.status_var).pack(anchor='w',pady=(0,8))
        ttk.Label(main,text='Report history').pack(anchor='w')
        cols = ('time','date','revenue','expenses','profit','status','pdf')
        self.tree = ttk.Treeview(main,columns=cols,show='headings',height=11)
        for c,w in zip(cols,[150,100,100,100,100,90,310]):
            self.tree.heading(c,text=c.upper())
            self.tree.column(c,width=w,anchor='w')
        self.tree.pack(fill='both',expand=True,pady=6)
        self.log = Text(main,height=5,wrap='word',bg='#0b1b31',fg='#cde8ff',font=('Consolas',10))
        self.log.pack(fill='x')
        self.log.insert('end','Ready. Create a sample CSV or select your own file.\n')
    def log_line(self,s):
        self.log.insert('end',f'[{datetime.now():%H:%M:%S}] {s}\n')
        self.log.see('end')
    def pick_csv(self):
        path = filedialog.askopenfilename(filetypes=[('CSV files','*.csv')])
        if path:self.csv_var.set(path)
    def pick_out(self):
        path = filedialog.askdirectory()
        if path:self.out_var.set(path)
    def values(self):
        try:
            datetime.strptime(self.time_var.get().strip(),'%H:%M')
        except ValueError:
            raise ValueError('Time must use HH:MM (24-hour clock)')
        cfg = {'csv_path':self.csv_var.get().strip(),'output_dir':self.out_var.get().strip(),'report_time':self.time_var.get().strip(),
               'currency':self.currency_var.get(),'recipient':self.recipient_var.get().strip(),'email_enabled':self.email_var.get()}
        if not cfg['csv_path'] or not Path(cfg['csv_path']).is_file():
            raise ValueError('Select an existing CSV source file')
        if not cfg['output_dir']:
            raise ValueError('Select an output folder')
        if cfg['email_enabled'] and not cfg['recipient']:
            raise ValueError('Enter an email recipient')
        return cfg
    def save(self):
        try:
            cfg = self.values()
            CONFIG.write_text(json.dumps(cfg,indent=2),encoding='utf-8')
            self.config = cfg
            self.log_line('Settings saved')
            return cfg
        except (ValueError,OSError) as exc:
            messagebox.showerror('Settings error',str(exc))
            return None
    def sample(self):
        path = filedialog.asksaveasfilename(defaultextension='.csv',initialfile='sample_transactions.csv',filetypes=[('CSV files','*.csv')])
        if path:
            with open(path,'w',newline='',encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(FIELDS)
                writer.writerows(SAMPLE)
            self.csv_var.set(path)
            self.log_line(f'Sample created: {path}')
    def run_now(self):
        cfg = self.save()
        if cfg:self.run_async(cfg,date.today())
    def run_async(self,cfg,day):
        if self.busy:
            self.log_line('Report already running')
            return
        self.busy = True
        self.status_var.set('Generating report...')
        def worker():
            result = run_report(cfg,day)
            self.root.after(0,lambda:self.finished(result))
        threading.Thread(target=worker,daemon=True).start()
    def finished(self,result):
        self.busy = False
        status,detail,pdf = result
        self.status_var.set(f'{status}: {detail}')
        self.log_line(f'{status}: {detail}' + (f' | {pdf}' if pdf else ''))
        self.refresh_history()
    def start(self):
        if self.save():
            self.running = True
            self.status_var.set(f'Scheduler active — daily at {self.time_var.get()} (local time)')
            self.log_line('Scheduler started; keep this application open')
    def stop(self):
        self.running = False
        self.status_var.set('Scheduler stopped')
        self.log_line('Scheduler stopped')
    def tick(self):
        if self.running:
            now = datetime.now()
            if now.strftime('%H:%M') >= self.config['report_time'] and self.last_run != now.date():
                self.last_run = now.date()
                self.run_async(dict(self.config),now.date())
        self.root.after(15000,self.tick)
    def refresh_history(self):
        for i in self.tree.get_children():self.tree.delete(i)
        with sqlite3.connect(DB) as con:
            for row in con.execute('SELECT created_at,report_date,revenue,expenses,profit,status,pdf_path FROM runs ORDER BY id DESC LIMIT 200'):
                self.tree.insert('',END,values=row)

def main():
    init_db()
    if len(sys.argv)>1 and sys.argv[1]=='--once':
        cfg = load_config()
        if len(sys.argv)>2:
            cfg['csv_path']=sys.argv[2]
        status,detail,pdf = run_report(cfg,date.today())
        print(status,detail,pdf)
        return 0 if status=='SUCCESS' else 1
    if len(sys.argv)>1 and sys.argv[1]=='--sample':
        path=Path(sys.argv[2] if len(sys.argv)>2 else 'sample_transactions.csv')
        with path.open('w',newline='',encoding='utf-8') as f:
            w=csv.writer(f);w.writerow(FIELDS);w.writerows(SAMPLE)
        print('Created',path)
        return 0
    root = Tk()
    App(root)
    root.mainloop()
    return 0

if __name__=='__main__':
    sys.exit(main())
