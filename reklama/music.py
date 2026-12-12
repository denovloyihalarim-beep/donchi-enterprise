import numpy as np, wave
import json,sys
D=json.load(open(sys.argv[1]))['durations']
ST=[sum(D[:i]) for i in range(len(D))]
TOT=sum(D)
SR=44100; DUR=TOT+1.0; N=int(SR*DUR)
rng=np.random.default_rng(7)
out=np.zeros((N,2))
BPM=120; B=60/BPM
def add(sig,t0,gain=1.0,pan=0.0):
    i=int(t0*SR); j=min(N,i+len(sig))
    if j<=i: return
    s=sig[:j-i]*gain
    out[i:j,0]+=s*(1-max(0,pan)); out[i:j,1]+=s*(1+min(0,pan))
def env(n,a=0.005,r=None):
    e=np.ones(n); na=max(1,int(a*SR)); e[:na]=np.linspace(0,1,na)
    if r: e*=np.exp(-np.arange(n)/(r*SR))
    return e
def lp(sig,alpha):
    y=np.zeros_like(sig); acc=0.0
    # simple one-pole via cumulative using scipy
    from scipy.signal import lfilter
    return lfilter([alpha],[1,alpha-1],sig)
def hp(sig,alpha):
    from scipy.signal import lfilter
    return sig-lfilter([alpha],[1,alpha-1],sig)
def kick():
    n=int(0.45*SR); tt=np.arange(n)/SR
    f=45+110*np.exp(-tt*30); ph=2*np.pi*np.cumsum(f)/SR
    return np.sin(ph)*np.exp(-tt*7)
def clap():
    n=int(0.25*SR); s=rng.standard_normal(n); s=hp(lp(s,0.5),0.08)
    return s*np.exp(-np.arange(n)/SR*18)*0.6
def hat(open_=False):
    n=int((0.18 if open_ else 0.05)*SR); s=hp(rng.standard_normal(n),0.6)
    return s*np.exp(-np.arange(n)/SR*(14 if open_ else 70))*0.35
def note(f,dur,kind='saw',det=0.0):
    n=int(dur*SR); tt=np.arange(n)/SR; s=np.zeros(n)
    for d in ([-det,0,det] if det else [0]):
        ff=f*(1+d)
        if kind=='saw':
            for h in range(1,9): s+=np.sin(2*np.pi*ff*h*tt)/h*((-1)**(h+1))
        else: s+=np.sin(2*np.pi*ff*tt)
    return s
def mfreq(m): return 440*2**((m-69)/12)
# chords Am F C G (midi roots)
prog=[(57,[57,60,64]),(53,[53,57,60]),(48,[52,55,60]),(55,[55,59,62])]
DROP=ST[2]; END=TOT-0.5
# ---- intro: clock tick + low drone + riser
for k in range(int(DROP/B)):
    t=k*B; n=int(0.03*SR); s=hp(rng.standard_normal(n),0.7)*np.exp(-np.arange(n)/SR*120)
    add(s,t,0.25,0.3 if k%2 else -0.3)
dr=note(mfreq(45),DROP,'saw',0.004); dr=lp(dr,0.02)*np.linspace(0.2,0.6,len(dr))
add(dr,0,0.18)
for k in range(int(4/B),int(DROP/B)):  # heartbeat kick from 4s
    if k%2==0: add(kick(),k*B,0.5)
# riser
n=int(1.6*SR); s=rng.standard_normal(n); tt=np.linspace(0,1,n)
s=hp(s,0.3)
s*= tt**2; add(lp(s,0.4)*0.5,DROP-1.6,0.6)
# ---- main groove from DROP
t=DROP; bar=0
while t<END-0.01:
    root,ch=prog[bar%4]
    for b in range(4):
        tb=t+b*B
        if tb>=END: break
        add(kick(),tb,0.9)
        if b in (1,3): add(clap(),tb,0.8)
        add(hat(),tb+B/2,0.8,0.25); add(hat(),tb+B/4,0.35,-0.25); add(hat(),tb+3*B/4,0.35,-0.25)
        for e in range(2):
            bs=note(mfreq(root-12),B/2*0.9,'saw'); bs=lp(bs,0.08)*env(len(bs),0.003,0.18)
            add(bs,tb+e*B/2,0.35)
    # pad
    pad=sum(note(mfreq(m),4*B,'saw',0.006) for m in ch); pad=lp(pad,0.05)*env(len(pad),0.15)
    pad*=np.minimum(1,np.linspace(4,0,len(pad))); add(pad,t,0.07)
    # pluck arp
    arp=[ch[0]+12,ch[1]+12,ch[2]+12,ch[1]+12]
    for k in range(8):
        tb=t+k*B/2
        if tb>=END: break
        pl=note(mfreq(arp[k%4]),0.35,'saw'); pl=lp(pl,0.25)*env(len(pl),0.002,0.08)
        add(pl,tb,0.12,0.4 if k%2 else -0.4)
    t+=4*B; bar+=1
# final hit
add(kick(),END,1.0); fin=sum(note(mfreq(m),1.5,'saw',0.006) for m in [57,60,64,69]); fin=lp(fin,0.06)*env(len(fin),0.01,0.5); add(fin,END,0.12)
# ---- sfx: whooshes at scene cuts, impacts, pops
def whoosh(d=0.5):
    n=int(d*SR); s=rng.standard_normal(n); tt=np.linspace(0,1,n)
    s=lp(s,0.15)*np.sin(np.pi*tt)**2; return s
def pop(f=900):
    n=int(0.12*SR); tt=np.arange(n)/SR; fr=f*(1+2*np.exp(-tt*60))
    return np.sin(2*np.pi*np.cumsum(fr)/SR)*np.exp(-tt*30)
def impact():
    n=int(1.2*SR); tt=np.arange(n)/SR; s=np.sin(2*np.pi*np.cumsum(40+80*np.exp(-tt*12))/SR)*np.exp(-tt*3)
    s+=lp(rng.standard_normal(n),0.2)*np.exp(-tt*8)*0.5; return s
cuts=ST[1:]
for c in cuts: add(whoosh(),c-0.3,0.5)
add(impact(),ST[0]+2.95,0.7)        # X stamp
add(impact(),DROP+0.15,0.6)  # logo reveal
for i in range(9): add(pop(700+i*60),ST[3]+0.5+i*0.18+0.2,0.18,(i%3-1)*0.5)
for i in range(4): add(pop(600),ST[1]+0.2+i*0.55+0.25,0.2,-0.4 if i%2==0 else 0.4)
for i in range(4): add(pop(1000),ST[4]+1.2+i*0.55+0.25,0.18)
for i in range(2): add(pop(800+i*200),ST[6]+1.2+i*0.4+0.2,0.25)
# master
out=out[:int(TOT*SR)]
out=np.tanh(out*1.2)
out/=np.max(np.abs(out))*1.12
fade=int(1.0*SR); out[-fade:]*=np.linspace(1,0,fade)[:,None]
w=wave.open(sys.argv[2],'wb'); w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
w.writeframes((out*32767).astype(np.int16).tobytes()); w.close()
print('ok')
