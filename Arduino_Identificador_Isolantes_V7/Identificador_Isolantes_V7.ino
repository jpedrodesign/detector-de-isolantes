#include <Arduino.h>
#include <EEPROM.h>
#include <math.h>
#include <stdlib.h>
#include <avr/interrupt.h>

const float R_CARGA=1000000.0f, VCC=5.0, VREF=1.1;
const uint16_t N=200;
float amostras[N]; uint16_t desvios[N];
struct Resultado { float media, dp, cv; uint16_t validas, usadas; };
struct Calibracao { uint32_t magic; float zero, dpZero, ganho; uint8_t temZero; };
const uint32_t MAGIC=0x49534F37UL;
Calibracao cal={MAGIC,0,0,1,0};
float ar=0;
bool temAr=false, monitor=false;
char comando[32]; uint8_t pos=0; bool excedeu=false;

Resultado adquirir(uint16_t quantidade);
float liquida(Resultado r);
bool util(Resultado r);

void hardware(){
  pinMode(7,INPUT); digitalWrite(7,LOW);
  pinMode(6,OUTPUT); digitalWrite(6,LOW);
  pinMode(A0,INPUT); digitalWrite(A0,LOW);
  ADCSRA &= ~_BV(ADEN); ADCSRB |= _BV(ACME);
  ADMUX &= 0xF0; DIDR0 |= _BV(ADC0D);
  ACSR=_BV(ACBG)|_BV(ACIC)|_BV(ACI);
  TCCR1A=0; TCCR1B=0; TCCR1C=0; TIMSK1=0;
  delay(50);
}
void descarregar(){
  DDRD &= ~_BV(DDD7); PORTD &= ~_BV(PORTD7);
  PORTD &= ~_BV(PORTD6); DDRD |= _BV(DDD6);
  delayMicroseconds(500);
}
float medirBruta(){
  descarregar();
  if(!(ACSR & _BV(ACO))) return NAN;
  uint8_t estado=SREG; cli();
  PORTD &= ~_BV(PORTD7); DDRD |= _BV(DDD7);
  DDRD &= ~_BV(DDD6);
  TCCR1B=0; TCNT1=0;
  TCCR1B=_BV(ICNC1); // filtro, borda descendente
  TIFR1=_BV(ICF1)|_BV(TOV1);
  TCCR1B=_BV(ICNC1)|_BV(CS10);
  PORTD |= _BV(PORTD7);
  while(!(TIFR1 & (_BV(ICF1)|_BV(TOV1)))){}
  uint8_t flags=TIFR1; uint16_t ticks=ICR1;
  TCCR1B=0;
  DDRD &= ~_BV(DDD7); PORTD &= ~_BV(PORTD7);
  PORTD &= ~_BV(PORTD6); DDRD |= _BV(DDD6);
  SREG=estado;
  if(!(flags&_BV(ICF1)) || (flags&_BV(TOV1)) || !ticks) return NAN;
  return ((float)ticks/F_CPU)*1e12/(-R_CARGA*log(1.0-VREF/VCC));
}
void ordenar(float *a,uint16_t n){
  for(uint16_t i=1;i<n;i++){float x=a[i]; int j=i-1; while(j>=0 && a[j]>x){a[j+1]=a[j];j--;} a[j+1]=x;}
}
float mediana(float *a,uint16_t n){return n%2?a[n/2]:(a[n/2-1]+a[n/2])*0.5;}
void ordenarU(uint16_t *a,uint16_t n){for(uint16_t i=1;i<n;i++){uint16_t x=a[i];int j=i-1;while(j>=0&&a[j]>x){a[j+1]=a[j];j--;}a[j+1]=x;}}
float medianaU(uint16_t *a,uint16_t n){return n%2?a[n/2]:((float)a[n/2-1]+a[n/2])*0.5f;}
Resultado adquirir(uint16_t quantidade){
  Resultado r={NAN,NAN,NAN,0,0};
  for(uint16_t i=0;i<quantidade;i++){
    float c=medirBruta(); if(isfinite(c)&&c>0) amostras[r.validas++]=c;
    delayMicroseconds(2000+(i%17)*137);
  }
  if(r.validas<quantidade*0.8) return r;
  ordenar(amostras,r.validas); float med=mediana(amostras,r.validas);
  for(uint16_t i=0;i<r.validas;i++) desvios[i]=(uint16_t)min(65535.0f,roundf(fabs(amostras[i]-med)*4.0f));
  ordenarU(desvios,r.validas);
  float limite=max(1.0f,3.5f*1.4826f*medianaU(desvios,r.validas)/4.0f);
  float media=0,m2=0;
  for(uint16_t i=0;i<r.validas;i++) if(fabs(amostras[i]-med)<=limite){
    r.usadas++; float d=amostras[i]-media; media+=d/r.usadas; m2+=d*(amostras[i]-media);
  }
  if(r.usadas<quantidade*0.8 || r.usadas<2) return r;
  r.media=media; r.dp=sqrt(max(0.0f,m2/(r.usadas-1))); r.cv=100*r.dp/media;
  return r;
}
float liquida(Resultado r){return cal.ganho*(r.media-cal.zero);}
bool util(Resultado r){return cal.temZero && isfinite(r.media) && isfinite(liquida(r)) && liquida(r)>0;}
void zerar(){
  Serial.println(F("Terminais abertos, sem placas ou capacitor.")); delay(1000);
  Resultado r=adquirir(N);
  if(!isfinite(r.media)||r.media<=0){Serial.print(F("[ERRO] Falha de aquisicao; validas="));Serial.print(r.validas);Serial.print(F(" usadas="));Serial.println(r.usadas);return;}
  if(r.media>30){Serial.print(F("[ERRO] Zero acima de 30 pF: "));Serial.println(r.media,3);return;}
  cal.zero=r.media;cal.dpZero=r.dp;cal.temZero=1;temAr=false;
  Serial.print(F("Capacitancia parasita: "));Serial.print(cal.zero,3);Serial.println(F(" pF"));
  Serial.println(F("[OK] Zero salvo. Refaca a referencia a."));
}
void calibrarCap(float ref){
  if(!cal.temZero){Serial.println(F("Execute z primeiro."));return;}
  if(!isfinite(ref)||ref<=0){Serial.println(F("Use k100, por exemplo."));return;}
  delay(1000);Resultado r=adquirir(N);
  if(!util(r)){Serial.println(F("[ERRO] Capacitancia de referencia invalida."));return;}
  float k=ref/(r.media-cal.zero);
  if(!isfinite(k)||k<0.1||k>10){Serial.println(F("[ERRO] Ganho fora da faixa."));return;}
  cal.ganho=k;temAr=false;
  Serial.print(F("[OK] Ganho: "));Serial.println(k,6);
}
void medirDireta(){
  if(!cal.temZero){Serial.println(F("Execute z primeiro."));return;}
  Resultado r=adquirir(N);
  if(!isfinite(r.media)){Serial.println(F("[ERRO] Falha de aquisicao."));return;}
  Serial.print(F("Capacitancia: "));Serial.print(liquida(r),3);Serial.println(F(" pF"));
}
void calibrarAr(){
  if(!cal.temZero){Serial.println(F("Execute z primeiro."));return;}
  Serial.println(F("Conecte a referencia: ar ou capacitor de teste."));delay(1000);
  Resultado r=adquirir(N);
  if(!util(r)){Serial.println(F("[ERRO] Referencia invalida; anterior preservada."));return;}
  ar=liquida(r);temAr=true;
  Serial.print(F("Capacitancia de referencia: "));Serial.print(ar,3);Serial.println(F(" pF"));
  Serial.println(F("[OK] Referencia salva."));
}
void faixa(float er,float lo,float hi,const __FlashStringHelper *nome){if(er>=lo&&er<=hi)Serial.println(nome);}
void identificar(float er){
  Serial.println(F("Materiais possiveis (faixas indicativas):"));
  faixa(er,0.95,1.05,F("Ar"));faixa(er,1.03,1.10,F("Isopor"));
  faixa(er,2,2.1,F("PTFE"));faixa(er,2.2,2.4,F("Polietileno"));
  faixa(er,2.2,2.6,F("Polipropileno"));faixa(er,2,4,F("Papel seco"));
  faixa(er,2.6,3.5,F("Acrilico"));faixa(er,3,5,F("PVC"));
  faixa(er,2.5,7,F("Borracha"));faixa(er,4,10,F("Vidro"));
  faixa(er,5,8,F("Mica"));faixa(er,6,12,F("Ceramica"));
}
void medirMaterial(){
  if(!cal.temZero||!temAr){Serial.println(F("Execute z e a primeiro."));return;}
  delay(1000);Resultado r=adquirir(N);
  if(!util(r)){Serial.println(F("[ERRO] Capacitancia invalida ou falha de aquisicao."));return;}
  float c=liquida(r),er=c/ar;
  if(!isfinite(er)||er<=0){Serial.println(F("[ERRO] Razao invalida."));return;}
  Serial.print(F("Capacitancia de referencia: "));Serial.print(ar,3);Serial.println(F(" pF"));
  Serial.print(F("Capacitancia do material: "));Serial.print(c,3);Serial.println(F(" pF"));
  Serial.print(F("Permissividade relativa: "));Serial.println(er,4);
  if(er<0.95)Serial.println(F("[AVISO] Verifique geometria e calibracao."));
  else identificar(er);
  Serial.print(F("DATA,"));Serial.print(c,4);Serial.print(',');Serial.println(er,4);
}
void status(){
  Serial.print(F("Zero valido: "));Serial.println(cal.temZero);
  Serial.print(F("C_parasita: "));Serial.println(cal.zero,3);
  Serial.print(F("Ganho: "));Serial.println(cal.ganho,6);
  Serial.print(F("Ar valido: "));Serial.println(temAr);
  if(temAr){Serial.print(F("C_ar: "));Serial.println(ar,3);}
}
void menu(){Serial.println(F("\nIDENTIFICADOR V7 | 115200 baud\nz: zero | k100: referencia pF | v: capacitancia\na: referencia | m: material | c: continuo | p: parar\ns: status | g: gravar zero/ganho | r: apagar | h: menu"));}
void executar(char *cmd){
  if(!cmd[0])return;
  monitor=false;
  if(cmd[0]=='k'){char *fim;float ref=strtod(cmd+1,&fim);if(fim==cmd+1||*fim){Serial.println(F("Use k100."));return;}calibrarCap(ref);return;}
  if(cmd[1]){Serial.println(F("Comando invalido."));return;}
  switch(cmd[0]){
    case 'z':zerar();break;case 'v':medirDireta();break;case 'a':calibrarAr();break;case 'm':medirMaterial();break;
    case 'c':monitor=true;break;case 'p':Serial.println(F("[OK] Monitoramento parado."));break;case 's':status();break;case 'h':menu();break;
    case 'g':if(cal.temZero){EEPROM.put(0,cal);Serial.println(F("[OK] Zero e ganho gravados."));}else Serial.println(F("Execute z primeiro."));break;
    case 'r':cal.magic=MAGIC;cal.zero=0;cal.dpZero=0;cal.ganho=1;cal.temZero=0;temAr=false;EEPROM.put(0,cal);Serial.println(F("[OK] Calibracao apagada."));break;
    default:Serial.println(F("Comando invalido."));
  }
}
void setup(){
  Serial.begin(115200);hardware();Calibracao salva;EEPROM.get(0,salva);
  if(salva.magic==MAGIC&&salva.temZero==1&&isfinite(salva.zero)&&salva.zero>0&&salva.zero<=30&&isfinite(salva.dpZero)&&salva.dpZero>=0&&isfinite(salva.ganho)&&salva.ganho>=0.1&&salva.ganho<=10){cal=salva;Serial.println(F("Zero e ganho recuperados; confira zero antes de usar."));}
  else Serial.println(F("Calibracao nova: ganho 1. Execute z e a."));
  menu();
}
void loop(){
  while(Serial.available()){
    char ch=Serial.read();if(ch=='\n'||ch=='\r'){
      if(excedeu)Serial.println(F("Comando longo demais."));else{comando[pos]=0;executar(comando);}pos=0;excedeu=false;
    }else if(ch!=' '&&ch!='\t'){if(pos<sizeof(comando)-1)comando[pos++]=(ch>='A'&&ch<='Z')?ch+32:ch;else excedeu=true;}
  }
  if(monitor){
    medirDireta();
    delay(300);
  }
}
