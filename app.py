import glob, sys, csv, math, statistics as st, sqlite3, re, uuid
from pathlib import Path
from datetime import datetime
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QBoxLayout, QComboBox, QDoubleSpinBox, QFileDialog,
    QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLayout, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QSplitter, QTabWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget
)
from PySide6.QtCore import QPoint, QRect, QSize, QTimer, Qt
import serial
from serial.tools.list_ports import comports
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
import matplotlib
matplotlib.rcParams.update({'font.size':9,'axes.titlesize':10,'axes.labelsize':9,'axes.edgecolor':'#c5d3e0','axes.labelcolor':'#3b5f80','xtick.color':'#56697c','ytick.color':'#56697c','axes.spines.top':False,'axes.spines.right':False})
from openpyxl import Workbook

DB=Path.home()/'.identificador_isolantes.sqlite3'

def arrow_icons():
    import tempfile
    d=Path(tempfile.gettempdir())/'isolantes_ui'; d.mkdir(exist_ok=True)
    for name,pts in (('up','2,7 6,3 10,7'),('down','2,3 6,7 10,3')):
        (d/f'{name}.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="10"><polyline points="{pts}" fill="none" stroke="#3b5f80" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    return d.as_posix()
FIELDS=['data','serie','material','grandeza','referencia','valor','capacitancia_pf','zero_pf','ganho','referencia_pf','origem']

def stats(rows):
    x=[r[5] for r in rows]; n=len(x); ref=rows[0][4]; m=st.mean(x); s=st.stdev(x) if n>1 else None
    d={'N':n,'Média':m,'Mediana':st.median(x),'Mínimo':min(x),'Máximo':max(x),'Amplitude':max(x)-min(x),'Variância amostral':s*s if s is not None else None,'DP / repetibilidade':s,'CV (%)':100*s/abs(m) if s is not None and m else None,'Erro padrão (independência presumida)':s/math.sqrt(n) if s is not None else None}
    if ref is not None:
        e=[v-ref for v in x]; d.update({'Referência':ref,'Viés':m-ref,'Erro absoluto da média':abs(m-ref),'MAE':st.mean(map(abs,e)),'RMSE':math.sqrt(st.mean(v*v for v in e)),'Erro absoluto máximo':max(map(abs,e)),'Erro relativo da média (%)':100*abs(m-ref)/abs(ref) if ref else None})
    return d

def paired(rows, cap=False):
    out=[]
    for r in rows:
        if r[3]!='Permissividade relativa' or r[6] is None: continue
        q=list(r)
        if cap: q[3]='Capacitância (pF)'; q[4]=r[11] if len(r)>11 else None; q[5]=r[6]
        out.append(q)
    return out

VISIBLE=['Data','Série','Material','C referência (pF)','C material (pF)','Zero (pF)','εr']
def visible(r): return [r[0],r[1],r[2],r[9],r[6],r[7],r[5] if r[3]=='Permissividade relativa' else None]

def fmt(v): return '—' if v is None else f'{v:.6g}' if isinstance(v,(float,int)) else str(v)

class FlowLayout(QLayout):
    """Layout que quebra os widgets em novas linhas quando falta largura."""
    def __init__(self, parent=None, spacing=8):
        super().__init__(parent); self._items=[]; self.setSpacing(spacing)
    def addItem(self,item): self._items.append(item)
    def count(self): return len(self._items)
    def itemAt(self,i): return self._items[i] if 0<=i<len(self._items) else None
    def takeAt(self,i): return self._items.pop(i) if 0<=i<len(self._items) else None
    def expandingDirections(self): return Qt.Orientation(0)
    def hasHeightForWidth(self): return True
    def heightForWidth(self,w): return self._do_layout(QRect(0,0,w,0),True)
    def setGeometry(self,rect): super().setGeometry(rect); self._do_layout(rect,False)
    def sizeHint(self): return self.minimumSize()
    def minimumSize(self):
        s=QSize()
        for it in self._items: s=s.expandedTo(it.minimumSize())
        m=self.contentsMargins(); return s+QSize(m.left()+m.right(),m.top()+m.bottom())
    def _do_layout(self,rect,test):
        m=self.contentsMargins(); r=rect.adjusted(m.left(),m.top(),-m.right(),-m.bottom()); sp=self.spacing()
        x,y,line=r.x(),r.y(),0
        for it in self._items:
            w=it.widget()
            if w is not None and w.isHidden(): continue
            hint=it.sizeHint()
            if x+hint.width()>r.right()+1 and line>0: x=r.x(); y+=line+sp; line=0
            if not test: it.setGeometry(QRect(QPoint(x,y),hint))
            x+=hint.width()+sp; line=max(line,hint.height())
        return y+line-rect.y()+m.bottom()

class App(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle('Isolantes | Laboratório de instrumentação'); self.resize(1360,880); self.setMinimumSize(480,520)
        self.setStyleSheet(self.stylesheet()); self._mode=None
        self.db=sqlite3.connect(DB); self.db.execute('CREATE TABLE IF NOT EXISTS medidas (data TEXT, serie TEXT, material TEXT, grandeza TEXT, referencia REAL, valor REAL, capacitancia_pf REAL, zero_pf REAL, ganho REAL, referencia_pf REAL, origem TEXT)'); self.db.commit()
        if 'nominal_cap' not in [r[1] for r in self.db.execute('PRAGMA table_info(medidas)')]: self.db.execute('ALTER TABLE medidas ADD COLUMN nominal_cap REAL'); self.db.commit()
        self.ser=None; self.pending=None; self.remaining=0; self.buf=b''; self.zero=None; self.gain=None; self.air=None; self.cap=None; self.meta=None; self.sid=None

        # Conteúdo rolável: em janelas pequenas tudo continua acessível
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame); scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); self.setCentralWidget(scroll)
        root=QWidget(); root.setObjectName('root'); scroll.setWidget(root); layout=QVBoxLayout(root); self.root_layout=layout; layout.setContentsMargins(24,20,24,16); layout.setSpacing(14)

        # Cabeçalho + conexão (lado a lado ou empilhados)
        self.top=QBoxLayout(QBoxLayout.Direction.LeftToRight); self.top.setSpacing(14); layout.addLayout(self.top)
        head=QVBoxLayout(); head.setSpacing(2)
        title=QLabel('Identificador de isolantes'); title.setObjectName('appTitle'); head.addWidget(title)
        subtitle=QLabel('Aquisição, histórico e análise metrológica'); subtitle.setObjectName('subtitle'); subtitle.setWordWrap(True); head.addWidget(subtitle)
        self.top.addLayout(head,0)
        connection=QGroupBox('Conexão serial'); connection.setObjectName('connectionBox'); cb=FlowLayout(connection,8); cb.setContentsMargins(12,14,12,10)
        self.port=QComboBox(); self.port.setEditable(True); self.port.setMinimumWidth(200); self.port.lineEdit().setPlaceholderText('/dev/ttyACM0'); cb.addWidget(self.port)
        self.button(cb,'⟳ Atualizar',self.ports,tip='Procurar portas seriais'); self.button(cb,'Conectar',self.connect_serial,'primary'); self.button(cb,'Desconectar',self.disconnect)
        self.state=QLabel('Desconectado'); self.state.setObjectName('state'); self.state.setAlignment(Qt.AlignmentFlag.AlignCenter); cb.addWidget(self.state)
        self.top.addWidget(connection,1)

        # Configuração: grade que muda de 4 → 2 → 1 coluna
        setup=QGroupBox('Configuração da aquisição'); self.form=QGridLayout(setup); self.form.setContentsMargins(14,16,14,14); self.form.setHorizontalSpacing(16); self.form.setVerticalSpacing(6)
        self.material=QLineEdit('Material'); self.kind=QComboBox(); self.kind.addItems(['Capacitância (pF)','Permissividade relativa']); self.kind.setCurrentIndex(1); self.refcap=QLineEdit(''); self.refcap.setPlaceholderText('Opcional, padrão em pF'); self.fser=QDoubleSpinBox(); self.fser.setRange(.001,1000000); self.fser.setValue(20); self.ref=QLineEdit(''); self.ref.setPlaceholderText('Vazio se desconhecido'); self.count=QSpinBox(); self.count.setRange(1,1000); self.count.setValue(10); self.fs=QDoubleSpinBox(); self.fs.setRange(.001,1000000); self.fs.setDecimals(3); self.fs.setValue(1000)
        self.fields=[]
        for label,w in [('Material / padrão',self.material),('Grandeza',self.kind),('Nominal εr (opcional)',self.ref),('Nominal capacitância (pF)',self.refcap),('Medições por série',self.count),('Fundo de escala C (pF)',self.fs),('Fundo de escala εr',self.fser)]:
            l=QLabel(label); l.setObjectName('fieldLabel'); w.setMinimumWidth(120); w.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed); self.fields.append((l,w))
        layout.addWidget(setup)

        # Operação: botões que quebram linha
        actions=QGroupBox('Operação'); ab=QVBoxLayout(actions); ab.setContentsMargins(14,16,14,12); ab.setSpacing(8)
        cal=FlowLayout(spacing=8); ab.addLayout(cal); t=QLabel('Calibração'); t.setObjectName('sectionLabel'); t.setMinimumWidth(90); cal.addWidget(t)
        for label,cmd in [('Zerar (z)','z'),('Referência (a)','a'),('Ganho 100 pF','k100'),('Salvar EEPROM','g'),('Status','s')]: self.button(cal,label,lambda checked=False,c=cmd:self.send(c))
        mea=FlowLayout(spacing=8); ab.addLayout(mea); t=QLabel('Medição'); t.setObjectName('sectionLabel'); t.setMinimumWidth(90); mea.addWidget(t)
        self.button(mea,'▶ Medir material',lambda:self.start(1),'primary'); self.button(mea,'▶▶ Medir série',lambda:self.start(self.count.value()),'primary'); self.button(mea,'■ Parar série',self.stop,'danger'); self.button(mea,'＋ Nova série',lambda:setattr(self,'sid',None))
        layout.addWidget(actions)

        # Indicadores: 4 ou 2 colunas
        dashboard=QFrame(); dashboard.setObjectName('dashboard'); self.cards=QGridLayout(dashboard); self.cards.setContentsMargins(0,0,0,0); self.cards.setSpacing(10); self.card_widgets=[]
        for attr,label,value in [('total_value','REGISTROS','0'),('series_value','SÉRIES','0'),('selected_value','NA SÉRIE ATUAL','0'),('mode_value','GRANDEZA','—')]:
            card=self.metric_card(label,value); self.card_widgets.append(card); setattr(self,attr,card.metric_value)
        layout.addWidget(dashboard)

        self.tabs=QTabWidget(); self.tabs.setDocumentMode(False); self.tabs.setMinimumHeight(440); layout.addWidget(self.tabs,1)
        # Histórico
        hist=QWidget(); hl=QVBoxLayout(hist); hl.setContentsMargins(12,12,12,12); hl.setSpacing(10)
        top_row=QHBoxLayout(); hl.addLayout(top_row); top_row.addWidget(QLabel('Série:')); self.series=QComboBox(); self.series.setMinimumWidth(160); self.series.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed); top_row.addWidget(self.series,1); self.history_info=QLabel('0 registros'); self.history_info.setObjectName('muted'); top_row.addWidget(self.history_info)
        tools=FlowLayout(spacing=8); hl.addLayout(tools); self.button(tools,'Exportar CSV',lambda:self.export(False)); self.button(tools,'Exportar Excel',lambda:self.export(True)); self.button(tools,'Excluir série',self.delete,'danger')
        self.table=QTableWidget(0,len(VISIBLE)); self.table.setHorizontalHeaderLabels(VISIBLE); self.table.setAlternatingRowColors(True); self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); self.table.setSortingEnabled(True); self.table.verticalHeader().setVisible(False); self.table.setWordWrap(False)
        hh=self.table.horizontalHeader(); hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch); hh.setMinimumSectionSize(90); hl.addWidget(self.table,1); self.tabs.addTab(hist,'Histórico')
        # Estatística
        stat=QWidget(); sl=QVBoxLayout(stat); sl.setContentsMargins(12,12,12,12); self.stat=QPlainTextEdit(); self.stat.setReadOnly(True); self.stat.setObjectName('report'); self.stat.setMinimumSize(220,120)
        self.fig=Figure(figsize=(9,5),constrained_layout=True); self.canvas=FigureCanvasQTAgg(self.fig); self.canvas.setMinimumSize(260,260); self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.stat_split=self.splitter(self.stat,self.canvas); sl.addWidget(self.stat_split); self.tabs.addTab(stat,'Estatística da série')
        # Metrologia
        met=QWidget(); ml=QVBoxLayout(met); ml.setContentsMargins(12,12,12,12); ml.setSpacing(10); mrow=QHBoxLayout(); ml.addLayout(mrow); self.button(mrow,'Calcular metrologia de C e εr',self.metrology,'primary'); mrow.addStretch()
        self.met=QPlainTextEdit(); self.met.setReadOnly(True); self.met.setObjectName('report'); self.met.setMinimumSize(220,110)
        self.mfig=Figure(figsize=(9,4),constrained_layout=True); self.mc=FigureCanvasQTAgg(self.mfig); self.mc.setMinimumSize(260,240); self.mc.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.met_split=self.splitter(self.met,self.mc); ml.addWidget(self.met_split,1); self.tabs.addTab(met,'Metrologia')
        # Serial
        self.log=QPlainTextEdit(); self.log.setReadOnly(True); self.log.setObjectName('console'); self.log.document().setMaximumBlockCount(2000); self.tabs.addTab(self.log,'Serial')

        self.statusBar().showMessage('Pronto. Conecte o Arduino para iniciar uma aquisição.')
        self.timer=QTimer(self); self.timer.timeout.connect(self.poll); self.timer.timeout.connect(self.update_badge); self.timer.start(40); self.ports(); self.apply_responsive(); self.refresh()

    def splitter(self,a,b):
        s=QSplitter(); s.setChildrenCollapsible(False); s.setHandleWidth(8); s.addWidget(a); s.addWidget(b); s.setStretchFactor(0,1); s.setStretchFactor(1,2); return s

    def resizeEvent(self,event):
        super().resizeEvent(event); self.apply_responsive()

    def apply_responsive(self):
        w=self.width()
        mode='wide' if w>=1180 else 'medium' if w>=820 else 'compact' if w>=600 else 'narrow'
        if mode==self._mode: return
        self._mode=mode
        m=24 if mode in ('wide','medium') else 12; self.root_layout.setContentsMargins(m,16 if m==24 else 10,m,12)
        self.top.setDirection(QBoxLayout.Direction.LeftToRight if mode=='wide' else QBoxLayout.Direction.TopToBottom)
        # formulário
        cols={'wide':4,'medium':3,'compact':2,'narrow':1}[mode]
        for l,wd in self.fields: self.form.removeWidget(l); self.form.removeWidget(wd)
        for c in range(4): self.form.setColumnStretch(c,1 if c<cols else 0)
        for i,(l,wd) in enumerate(self.fields): r,c=divmod(i,cols); self.form.addWidget(l,r*2,c); self.form.addWidget(wd,r*2+1,c)
        # cartões
        ccols=4 if mode in ('wide','medium') else 2
        for card in self.card_widgets: self.cards.removeWidget(card)
        for c in range(4): self.cards.setColumnStretch(c,1 if c<ccols else 0)
        for i,card in enumerate(self.card_widgets): self.cards.addWidget(card,i//ccols,i%ccols)
        # relatórios ao lado ou acima dos gráficos
        side=mode in ('wide','medium')
        for s,txt,mx in ((self.stat_split,self.stat,230),(self.met_split,self.met,210)):
            s.setOrientation(Qt.Orientation.Horizontal if side else Qt.Orientation.Vertical)
            txt.setMaximumHeight(16777215 if side else mx)
            s.setSizes([340,760] if side else [mx,500])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch if mode!='narrow' else QHeaderView.ResizeMode.ResizeToContents)
        self.tabs.setMinimumHeight(440 if side else 380)

    def update_badge(self):
        tone='ok' if self.ser and not self.pending else 'busy' if self.ser else 'off'
        if self.state.property('tone')!=tone:
            self.state.setProperty('tone',tone); self.state.style().unpolish(self.state); self.state.style().polish(self.state)

    def stylesheet(self):
        return '''
        QMainWindow, QWidget#root, QScrollArea, QScrollArea > QWidget > QWidget { background: #f3f6fa; }
        QWidget { color: #1f2f3f; font-size: 13px; }
        QLabel { background: transparent; }
        QGroupBox { background: #ffffff; border: 1px solid #dde5ee; border-radius: 12px; margin-top: 12px; padding-top: 6px; font-weight: 600; }
        QGroupBox::title { subcontrol-origin: margin; left: 14px; top: 2px; padding: 0 6px; color: #3b5f80; background: transparent; }
        #appTitle { color: #0f3557; font-size: 24px; font-weight: 700; }
        #subtitle, #muted { color: #6b7c8f; }
        #fieldLabel { color: #56697c; font-size: 12px; font-weight: 600; padding-top: 4px; }
        #sectionLabel { color: #8293a5; font-size: 11px; font-weight: 700; text-transform: uppercase; padding: 8px 0; }
        #connectionBox { background: #eef5fc; border-color: #cddff0; }
        #dashboard { background: transparent; }
        QFrame#metricCard { background: #ffffff; border: 1px solid #dde5ee; border-left: 4px solid #2f80c0; border-radius: 10px; }
        QLabel#metricLabel { color: #6b7c8f; font-size: 10px; font-weight: 700; letter-spacing: 1px; }
        QLabel#metricValue { color: #0f3557; font-size: 22px; font-weight: 700; }
        #state { background: #fdecec; color: #a33a3a; border-radius: 13px; padding: 6px 14px; font-weight: 600; }
        #state[tone="ok"] { background: #e3f6ea; color: #1d7a45; }
        #state[tone="busy"] { background: #fff4d6; color: #8a5b00; }
        QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 7px; padding: 6px 8px; min-height: 20px; selection-background-color: #2f80c0; }
        QSpinBox, QDoubleSpinBox { padding-right: 24px; }
        QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: none; border-left: 1px solid #e3eaf1; border-top-right-radius: 7px; background: #f6f9fc; }
        QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 22px; border: none; border-left: 1px solid #e3eaf1; border-bottom-right-radius: 7px; background: #f6f9fc; }
        QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover { background: #e3eef8; }
        QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 24px; border: none; border-left: 1px solid #e3eaf1; }
        QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(ICONS/up.svg); width: 10px; height: 8px; }
        QSpinBox::down-arrow, QDoubleSpinBox::down-arrow, QComboBox::down-arrow { image: url(ICONS/down.svg); width: 10px; height: 8px; }
        QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover { border-color: #93b4d0; }
        QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid #2f80c0; }
        QPushButton { background: #ffffff; border: 1px solid #c3d1de; border-radius: 7px; padding: 7px 14px; color: #254b67; font-weight: 500; }
        QPushButton:hover { background: #eaf3fa; border-color: #5e9bc4; }
        QPushButton:pressed { background: #d8eaf6; }
        QPushButton#primary { background: #1f6fae; border-color: #1f6fae; color: #ffffff; font-weight: 600; }
        QPushButton#primary:hover { background: #2a80c4; }
        QPushButton#primary:pressed { background: #185a8e; }
        QPushButton#danger { color: #b03a3a; border-color: #e5b9b9; }
        QPushButton#danger:hover { background: #fdf0f0; border-color: #d48686; }
        QTabWidget::pane { border: 1px solid #dde5ee; background: #ffffff; border-radius: 10px; top: -1px; }
        QTabWidget > QWidget > QWidget { background: #ffffff; }
        QTabBar::tab { background: transparent; padding: 9px 18px; margin-right: 4px; color: #5b6f82; border: none; border-bottom: 3px solid transparent; }
        QTabBar::tab:hover { color: #1f6fae; }
        QTabBar::tab:selected { color: #1f6fae; font-weight: 600; border-bottom: 3px solid #1f6fae; }
        QTableWidget { background: #ffffff; alternate-background-color: #f6f9fc; border: 1px solid #e3eaf1; border-radius: 8px; gridline-color: #edf2f7; selection-background-color: #cfe5f6; selection-color: #0f3557; }
        QHeaderView::section { background: #f0f5fa; color: #3b5f80; border: none; border-bottom: 1px solid #d5e1ec; padding: 8px 6px; font-weight: 600; }
        QPlainTextEdit#console { background: #14232f; color: #cdeedd; border-radius: 8px; padding: 10px; font-family: monospace; }
        QPlainTextEdit#report { background: #fbfdff; color: #2d4052; border: 1px solid #e1e8ef; border-radius: 8px; padding: 10px; font-family: monospace; }
        QSplitter::handle { background: transparent; }
        QSplitter::handle:hover { background: #dbe7f2; border-radius: 3px; }
        QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
        QScrollBar::handle:vertical { background: #c5d3e0; border-radius: 4px; min-height: 30px; }
        QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
        QScrollBar::handle:horizontal { background: #c5d3e0; border-radius: 4px; min-width: 30px; }
        QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
        QStatusBar { background: #eaf1f7; color: #526779; }
        '''.replace('ICONS',arrow_icons())
    def metric_card(self, label, value):
        card=QFrame(); card.setObjectName('metricCard'); card.setMinimumHeight(66); box=QVBoxLayout(card); box.setContentsMargins(14,9,14,9); box.setSpacing(2)
        title=QLabel(label); title.setObjectName('metricLabel'); number=QLabel(value); number.setObjectName('metricValue'); number.setMinimumWidth(0); box.addWidget(title); box.addWidget(number); card.metric_value=number; return card
    def button(self,l,t,f,kind=None,tip=None):
        b=QPushButton(t); b.clicked.connect(f); b.setCursor(Qt.CursorShape.PointingHandCursor)
        if kind: b.setObjectName(kind)
        if tip: b.setToolTip(tip)
        l.addWidget(b); return b
    def ports(self):
        previous=self.port.currentText().strip()
        try:
            found={p.device for p in comports()}
        except Exception as e:
            found=set(); self.log.appendPlainText(str(e))
        for pattern in ('/dev/ttyACM*','/dev/ttyUSB*','/dev/serial/by-id/*'):
            found.update(glob.glob(pattern))
        self.port.clear(); self.port.addItems(sorted(found))
        if previous and (previous in found or not found): self.port.setEditText(previous)
        if not found and not self.ser:
            self.state.setText('Nenhuma porta detectada; digite manualmente')
            self.log.appendPlainText('Nenhuma porta detectada. Confira USB e ls /dev/ttyACM* /dev/ttyUSB*.')
        elif not self.ser: self.state.setText(f'{len(found)} porta(s) encontrada(s)')
    def connect_serial(self):
        if self.ser: return
        if not self.port.currentText().strip():
            QMessageBox.warning(self,"Porta serial","Conecte o Arduino, atualize as portas ou digite o caminho manualmente."); return
        try:
            self.ser=serial.Serial(self.port.currentText().strip(),115200,timeout=0,write_timeout=1); self.buf=b''; self.zero=self.gain=self.air=None; self.state.setText('Conectado; aguardando inicialização'); QTimer.singleShot(2200,lambda:self.send('s') if self.ser and not self.pending else None)
        except Exception as e:
            self.log.appendPlainText(str(e)); QMessageBox.warning(self,"Falha na conexão",str(e))
    def disconnect(self):
        self.remaining=0; self.pending=None
        if self.ser: self.ser.close(); self.ser=None
        self.state.setText('Desconectado')
    def send(self,c):
        if not self.ser or self.pending: self.log.appendPlainText('Conecte ou aguarde a operação atual.'); return False
        try:
            if c=='m': self.air_before=self.air; self.air=None
            if c in ('z','a') or c.startswith('k'): self.last_cal=None
            self.ser.write((c+'\n').encode()); self.pending=c; self.deadline=__import__('time').monotonic()+12; self.log.appendPlainText('> '+c); return True
        except Exception as e: self.log.appendPlainText(str(e)); self.disconnect(); return False
    def poll(self):
        if not self.ser: return
        try:
            self.buf+=self.ser.read(self.ser.in_waiting or 1)
            while b'\n' in self.buf:
                line,self.buf=self.buf.split(b'\n',1); self.line(line.decode(errors='replace').strip())
            if self.pending and __import__('time').monotonic()>self.deadline: self.log.appendPlainText('Tempo limite; reconecte antes de repetir.'); self.disconnect()
        except Exception as e: self.log.appendPlainText(str(e)); self.disconnect()
    def line(self,l):
        self.log.appendPlainText(l); c=self.pending
        if l.startswith('IDENTIFICADOR'): self.zero=self.gain=self.air=None
        if not c: return
        if l.startswith('[ERRO]') or l.startswith('Execute '): self.remaining=0; self.pending=None; return
        def val(): return float(l.split(':',1)[1].strip().split()[0])
        if l.startswith('Capacitancia parasita:'): self.zero=val(); self.air=None
        if l.startswith('C_parasita:'): self.zero=val()
        if l.startswith('Ganho:') or l.startswith('[OK] Ganho:'): self.gain=val()
        if l.startswith('Ar valido:') and val()==0: self.air=None; self.pending=None
        if l.startswith('C_ar:'): self.air=val(); self.pending=None
        if c=='a' and l.startswith('Capacitancia de referencia:'): self.air=val()
        if c=='m' and l.startswith('Capacitancia de referencia:'): self.air=val(); self.material_cap=None
        if c=='m' and l.startswith('Capacitancia do material:'): self.material_cap=val()
        if c=='v' and l.startswith('Capacitancia:'): self.record(val(),val()); self.next_measure()
        elif c=='m' and l.startswith('DATA,'):
            p=l.split(','); cap,er=float(p[1]),float(p[2])
            if self.air is None or self.air<=0 or not all(map(math.isfinite,(self.air,cap,er))) or cap<=0 or er<=0:
                self.log.appendPlainText('Resultado inválido; não salvo.'); self.remaining=0; self.pending=None; return
            self.record(er,cap); self.last_cal=(self.zero,self.gain,self.air); self.next_measure()
        elif l.startswith('[OK]'):
            if c.startswith('k'): self.air=None
            self.pending=None
        self.state.setText('Conectado')
    def metadata(self):
        t=self.ref.text().strip().replace(',','.'); ref=float(t) if t else None
        if ref is not None and not math.isfinite(ref): raise ValueError('Referência inválida')
        cap=float(self.refcap.text().strip().replace(',','.')) if self.refcap.text().strip() else None
        if cap is not None and (not math.isfinite(cap) or cap<=0): raise ValueError('Nominal C inválido')
        return self.material.text().strip() or 'Sem nome',self.kind.currentText(),ref,cap
    def start(self, quantidade=1, cmd='m'):
        if self.pending or self.remaining or not self.ser:
            QMessageBox.warning(self,'Aquisição','Conecte o Arduino ou aguarde a operação atual.'); return
        self.kind.setCurrentIndex(1 if cmd=='m' else 0)
        try: self.meta=self.metadata()
        except ValueError as e: QMessageBox.warning(self,'Referência',str(e)); return
        if self.meta != getattr(self,'last_meta',None) or (self.zero,self.gain,self.air)!=getattr(self,'last_cal',None) or not self.sid:
            self.sid=uuid.uuid4().hex[:12]
        self.last_meta=self.meta; self.last_cal=(self.zero,self.gain,self.air)
        self.remaining=quantidade; self.measure_cmd=cmd
        if not self.send(cmd): self.remaining=0
    def next_measure(self):
        self.pending=None; self.remaining=max(0,self.remaining-1)
        if self.remaining: QTimer.singleShot(350,lambda:self.send(self.measure_cmd) if self.remaining and not self.pending else None)
    def stop(self): self.remaining=0
    def record(self,v,cap,origin='Arduino'):
        if not math.isfinite(v): return
        row=(datetime.now().isoformat(timespec='seconds'),self.sid,*self.meta[:3],v,cap,self.zero,self.gain,self.air,origin,self.meta[3])
        self.db.execute('INSERT INTO medidas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',row); self.db.commit(); self.refresh(self.sid)
    def rows(self): return self.db.execute('SELECT * FROM medidas ORDER BY rowid').fetchall()
    def refresh(self,sid=None):
        sid=sid or self.series.currentData(); rows=self.rows(); self.table.setRowCount(len(rows))
        for i,r in enumerate(rows):
            for j,v in enumerate(visible(r)): self.table.setItem(i,j,QTableWidgetItem(fmt(v)))
        self.series.blockSignals(True); self.series.clear(); seen=set()
        for r in reversed(rows):
            if r[1] not in seen: self.series.addItem(f'{r[2]} | {r[3]} | {r[1]}',r[1]); seen.add(r[1])
        i=self.series.findData(sid); self.series.setCurrentIndex(max(0,i)); self.series.blockSignals(False); self.refresh_stats()
        self.history_info.setText(f'{len(rows)} registro(s) | {self.series.count()} série(s)')
        selected=[r for r in rows if r[1]==self.series.currentData()]
        self.total_value.setText(str(len(rows))); self.series_value.setText(str(self.series.count())); self.selected_value.setText(str(len(selected)))
        self.mode_value.setText(selected[0][3] if selected else '—')
    def refresh_stats(self,*args):
        rows=[r for r in self.rows() if r[1]==self.series.currentData()]; self.fig.clear(); self.fig.patch.set_facecolor('#ffffff'); lines=[]
        for i,cap in enumerate((True,False)):
            g=paired(rows,cap)
            if not g: continue
            label=g[0][3]; lines.append(label); lines.extend(f'{k}: {fmt(v)}' for k,v in stats(g).items()); lines.append('')
            x=[r[5] for r in g]; a=self.fig.add_subplot(2,2,2*i+1); a.set_facecolor('#f8fbfd'); a.plot(range(1,len(x)+1),x,'o-',color='#1976a8',markerfacecolor='#ffffff',markeredgewidth=1.5); a.set_title('Evolução das medições',loc='left',fontweight='bold'); a.set_ylabel(label); a.set_xlabel('Medição'); a.grid(True,alpha=.22); b=self.fig.add_subplot(2,2,2*i+2); b.set_facecolor('#f8fbfd'); b.hist(x,bins='auto',color='#55a6c8',edgecolor='#ffffff'); b.set_title('Distribuição',loc='left',fontweight='bold'); b.set_xlabel(label); b.set_ylabel('Frequência'); b.grid(True,axis='y',alpha=.22)
        self.stat.setPlainText('\n'.join(lines)); self.canvas.draw_idle()
    def metrology(self):
        self.mfig.clear(); self.mfig.patch.set_facecolor('#ffffff'); lines=[]
        selected=[r for r in self.rows() if r[1]==self.series.currentData()]
        if not selected: self.met.clear(); self.mc.draw_idle(); return
        # Same stored zero, gain and air reference; user must ensure physical conditions match.
        config=selected[0][7:10]; rows=[r for r in self.rows() if r[7:10]==config]
        for i,cap in enumerate((True,False)):
            g=paired(rows,cap); fs=self.fs.value() if cap else self.fser.value(); label='Capacitância (pF)' if cap else 'Permissividade relativa'; lines.extend([label,f'Fundo de escala configurado (não validado): {fs:g}'])
            groups={}; series={}
            for r in g:
                series.setdefault(r[1],[]).append(r[5])
                if r[4] is not None: groups.setdefault(r[4],[]).append(r[5])
            for sid,vals in series.items(): lines.append(f'Repetibilidade / precisão (DP) {sid}: {fmt(st.stdev(vals) if len(vals)>1 else None)}')
            if not groups: lines.append('Exatidão, classe e linearidade: requerem referências nominais.'); continue
            x=np.array(sorted(groups)); y=np.array([st.mean(groups[v]) for v in x]); errors=[abs(r[5]-r[4]) for r in g if r[4] is not None]; emax=max(errors)
            lines.extend([f'Erro máximo observado: {emax:.6g}',f'Índice experimental de classe: {100*emax/fs:.4g}% FE (não certificado)'])
            for v in x: lines.append(f'Referência {v:g}: viés {st.mean(groups[v])-v:.6g}; MAE {st.mean(abs(t-v) for t in groups[v]):.6g}')
            a=self.mfig.add_subplot(1,2,i+1); a.set_facecolor('#f8fbfd'); a.scatter(x,y,label='Médias',s=52,color='#1976a8',zorder=3); a.plot(x,x,'--',label='Ideal',color='#7a8b99'); a.set_title(label,loc='left',fontweight='bold'); a.set_xlabel('Nominal'); a.set_ylabel('Medido'); a.grid(True,alpha=.22)
            if len(x)>=3:
                slope,inter=np.polyfit(x,y,1); pred=slope*x+inter; res=y-pred; den=sum((y-y.mean())**2); lines.extend([f'Sensibilidade: {slope:.6g}',f'Intercepto: {inter:.6g}',f'Não linearidade máxima: {max(abs(res)):.6g} ({100*max(abs(res))/fs:.4g}% FE)',f'R²: {fmt(1-sum(res**2)/den if den else None)}']); a.plot(x,pred,label='Ajuste')
            else: lines.append('Linearidade: requer 3 referências distintas.')
            if min(x)<0 or max(x)>fs: lines.append('Referências fora da faixa configurada.')
            a.legend()
        lines.append('Compare apenas séries com condições físicas e calibração equivalentes. Classe não certificada.'); self.met.setPlainText('\n'.join(lines)); self.mc.draw_idle()
    def delete(self):
        sid=self.series.currentData()
        if sid and QMessageBox.question(self,'Excluir','Excluir definitivamente a série selecionada?')==QMessageBox.StandardButton.Yes: self.db.execute('DELETE FROM medidas WHERE serie=?',(sid,)); self.db.commit(); self.refresh()
    def export(self,excel):
        path,_=QFileDialog.getSaveFileName(self,'Exportar','medicoes.xlsx' if excel else 'medicoes.csv','Excel (*.xlsx)' if excel else 'CSV (*.csv)')
        if not path:return
        rows=self.rows()
        try:
            if excel:
                w=Workbook(); s=w.active;s.title='Medicoes';s.append(VISIBLE)
                for r in rows:s.append(visible(r))
                t=w.create_sheet('Estatisticas');t.append(['Serie','Indicador','Valor']); groups={}
                for r in rows:groups.setdefault(r[1],[]).append(r)
                for sid,g in groups.items():
                    for cap in (True,False):
                        q=paired(g,cap)
                        if q:
                            for k,v in stats(q).items():t.append([sid,q[0][3]+' | '+k,v])
                u=w.create_sheet('Metrologia');u.append(['Resultado']); self.metrology()
                for line in self.met.toPlainText().splitlines():u.append([line])
                w.save(path)
            else:
                with open(path,'w',encoding='utf-8-sig',newline='') as f:wr=csv.writer(f,delimiter=';');wr.writerow(VISIBLE);wr.writerows(map(visible,rows))
        except Exception as e: QMessageBox.warning(self,'Exportação',str(e))
    def closeEvent(self,event): self.disconnect(); self.db.close(); event.accept()

if __name__=='__main__':
    app=QApplication(sys.argv); app.setStyle('Fusion'); win=App(); win.show(); sys.exit(app.exec())
