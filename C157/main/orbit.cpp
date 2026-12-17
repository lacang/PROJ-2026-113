#include "orbit.h"
#include "atlas.h"
#include <cmath>
#include <cstring>
#include <cstdio>
#include <algorithm>
#include <cstdlib>

namespace orbit {
namespace {
constexpr const char* status[]={"执行中","待确认","已完成","异常","已暂停","已取消","待更新"};
constexpr const char* agents[]={"Codex CLI","Hermes","大肥鱼"};
constexpr const char* pages[]={"工作台","任务队列","语音助手","运行分析","控制中心","任务详情","确认取消","动态记录"};
constexpr const char* tags[]={"接收任务","分析任务","执行命令","修改文件","调用工具","更新计划","搜索资料","收到回复","本轮完成","执行异常","等待事件"};
constexpr const char* aliases[]={"Codex 任务 01","Codex 任务 02","Codex 任务 03","Codex 任务 04","Codex 任务 05","Codex 任务 06","Codex 任务 07","Codex 任务 08"};
using P=uint16_t;
constexpr P rgb(unsigned v){return ((v>>8)&0xf800)|((v>>5)&0x07e0)|((v>>3)&0x1f);}
constexpr P ink=rgb(0x121f43),white=rgb(0xf9fbff),soft=rgb(0xd1ddfa),mint=rgb(0x77fbe0),blue=rgb(0x83dfff);
constexpr P colors[]={mint,rgb(0xffca82),blue,rgb(0xffa0ac),rgb(0xdbc0ff),soft,soft};
constexpr P tileTop[]={rgb(0x64e1ff),rgb(0xffcf79),rgb(0x62edd7)};
constexpr P tileBottom[]={rgb(0x2a52ee),rgb(0xfb5c45),rgb(0x0280aa)};
int bound(int a,int lo,int hi){return std::max(lo,std::min(a,hi));}
P mix(P x,P y,int alpha) {
    unsigned a=alpha,b=256-a;
    auto blend=[&](int shift,int mask){
        return (((((x>>shift)&mask)*b+((y>>shift)&mask)*a)+128)>>8)<<shift;
    };
    return blend(11,31)|blend(5,63)|blend(0,31);
}
struct Graphics {
    P* p;
    void put(int x,int y,P c,int a=256){
        if(unsigned(x)>=side||unsigned(y)>=side)return;
        P &v=p[y*side+x];v=a==256?c:mix(v,c,a);
    }
    void wallpaper(){
        for(int x=0;x<side;x++){
            float u=x/480.f;
            int a=int(260+114*std::cos(u*3.65f)),b=int(195+125*std::sin(u*3.9f-.55f));
            int c=int(390+55*std::cos(u*4.9f+.4f));
            for(int y=0;y<side;y++){
                P v=mix(rgb(0x0c2149),rgb(0x4371c1),bound(x/2+y/3,0,255));
                int dx=x-441,dy=y-180;
                v=mix(v,rgb(0xef6492),bound(250-(dx*dx+dy*dy)/230,0,240));
                if(y>a)v=mix(rgb(0xbda5ff),rgb(0x1a2375),bound((y-a)*2,0,250));
                if(y>b)v=mix(rgb(0x68deff),rgb(0x122262),bound((y-b)+x/2,0,249));
                if(y>c)v=mix(rgb(0xbb82fb),rgb(0x101433),bound((y-c)+x/2,0,246));
                if(y==a||y==b||y==c)v=mix(v,white,115);
                p[y*side+x]=v;
            }
        }
    }
    // A rounded span per scanline. Only the rim needs fractional coverage.
    void box(int x,int y,int w,int h,int r,P top,P bottom,int alpha=256,int rim=0){
        if(w<=0||h<=0)return;
        r=std::min({r,w/2,h/2});
        for(int j=0;j<h;j++){
            int yy=y+j;if(unsigned(yy)>=side)continue;
            int edge=std::min(j,h-j-1);
            float dy=r-edge-.5f;
            float gap=edge>=r?0.f:r-std::sqrt(float(r*r)-dy*dy);
            int inset=int(gap),from=x+inset,to=x+w-inset-1;
            P col=mix(top,bottom,j*256/h);
            P line=rim&&edge==0?mix(col,white,rim):col;
            for(int i=std::max(0,from);i<=std::min(to,479);i++){
                int d=std::min(i-from,to-i);
                int aa=d?alpha:int(alpha*(1-gap+inset));
                put(i,yy,(!d&&rim)?mix(line,white,rim):line,aa);
            }
        }
    }
    void glass(int x,int y,int w,int h,int r=24,bool active=false){
        box(x,y+3,w,h,r,ink,ink,48);
        box(x,y,w,h,r,active?rgb(0x547cd8):rgb(0x314b7c),active?rgb(0x495db0):rgb(0x202c55),active?225:173,85);
    }
    void dot(int x,int y,int r,P color){box(x-r,y-r,r*2+1,r*2+1,r,color,color);}
    void line(int x,int y,int x1,int y1,P color,int r=1){
        int n=std::max({1,std::abs(x1-x),std::abs(y1-y)});
        for(int i=0;i<=n;i++)dot(x+(x1-x)*i/n,y+(y1-y)*i/n,r,color);
    }
    void ring(int x,int y,int radius,float progress,int thick=8){
        for(int i=0;i<360;i++){
            float a=(i-90)*.017453293f;
            int dx=int(std::round(radius*std::cos(a))),dy=int(std::round(radius*std::sin(a)));
            dot(x+dx,y+dy,thick/2,i<progress*360?mix(rgb(0x8d9aff),mint,i*256/360):rgb(0x63699d));
        }
        if(progress>0)dot(x,y-radius,thick/2,rgb(0x8d9aff));
    }
    // The atlas stores 4-bit alpha and variable advances, not whole screens.
    void txt(int x,int y,const char* text,int size=17,P col=white,int align=0){
        using namespace atlas;
        const Glyph *g=size==14?glyphs14:size==22?glyphs22:size==28?glyphs28:glyphs17;
        auto data=size==14?bytes14:size==22?bytes22:size==28?bytes28:bytes17;
        constexpr int n=sizeof(glyphs14)/sizeof(*glyphs14);
        const Glyph *sequence[80];int len=0,width=0;
        auto s=reinterpret_cast<const unsigned char*>(text);
        while(*s&&len<80){
            int cp=*s++;
            if(cp>=224&&s[0]&&s[1]){cp=((cp&15)<<12)|((s[0]&63)<<6)|(s[1]&63);s+=2;}
            else if(cp>127&&*s)cp=((cp&31)<<6)|(*s++&63);
            auto q=std::lower_bound(g,g+n,cp,[](const Glyph& a,int c){return a.code<c;});
            if(q==g+n||q->code!=cp)continue;
            sequence[len++]=q;width+=q->advance;
        }
        x-=align*width/2;
        for(int k=0;k<len;k++){
            const auto& q=*sequence[k];auto a=data+q.offset;
            for(int j=0;j<q.h;j++)for(int i=0;i<q.w;i+=2){
                int v=*a++;if(!v)continue;
                int tx=x+i+q.left,ty=y+j+q.top;
                if(v>>4)put(tx,ty,col,(v>>4)*17);
                if(v&15)put(tx+1,ty,col,(v&15)*17);
            }
            x+=q.advance;
        }
    }
    void button(int x,int y,int w,int h,const char* label,bool highlight=false){
        glass(x,y,w,h,h/2,highlight);
        txt(x+w/2,y+h/2,label,17,white,1);
    }
    void tile(int x,int y,int a){
        box(x-18,y-18,36,36,11,tileTop[a],tileBottom[a],256,80);
        if(a==0){
            line(x-9,y-7,x-2,y,white);line(x-2,y,x-9,y+7,white);line(x+1,y+7,x+9,y+7,white);
        }else if(a==1){
            line(x-10,y-6,x+9,y-6,white);line(x+9,y-6,x+4,y+1,white);
            line(x+4,y+1,x-2,y+1,white);line(x-2,y+1,x-8,y+8,white);line(x-6,y-3,x-2,y+1,white);
        }else{
            for(int i=-8;i<=8;i++){int h=6-i*i/11;dot(x+i-2,y-h,1,white);dot(x+i-2,y+h,1,white);}
            line(x+6,y,x+11,y+5,white);line(x+6,y,x+11,y-5,white);dot(x-5,y,1,white);
        }
    }
    void state(int x,int y,Status s){
        P c=colors[s];box(x-36,y-14,72,28,14,ink,ink,154);dot(x-23,y,3,c);txt(x+5,y,status[s],14,c,1);
    }
    void voiceOrb(int x,int y,int radius,int phase){
        for(int j=-radius;j<=radius;j++){
            int w=int(std::sqrt(float(radius*radius-j*j)));
            for(int i=-w;i<=w;i++){
                P a=mix(rgb(0x4af6ff),rgb(0x4c52fc),(i+j+2*radius)*64/radius);
                P c=mix(a,rgb(0xff60cf),bound((i+j)*124/radius,0,255));
                int rim=(i*i+j*j)*256/(radius*radius);
                put(x+i,y+j,mix(c,white,bound((rim-202)*3,0,163)));
            }
        }
        for(int k=-2;k<=2;k++){
            int h=phase<0?15-std::abs(k)*5:5+int((1+std::sin(phase*.2f+k*2))*7);
            box(x+6*k-2,y-h,4,h*2,2,white,white);
        }
    }
    void dock(Page page){
        glass(16,403,448,64,32);
        for(int i=0;i<5;i++){
            int x=64+i*88;
            if(i==2){voiceOrb(x,431,30,-1);continue;}
            if(i==page)box(x-39,408,78,54,26,white,soft,54,100);
            if(!i)for(int b=0;b<4;b++)box(x-10+(b%2)*11,414+b/2*11,9,9,3,white,white);
            if(i==1)for(int j=416;j<=432;j+=8){dot(x-9,j,2,white);line(x-3,j,x+9,j,white);}
            if(i==3){
                line(x-11,424,x-6,424,white);line(x-6,424,x-3,415,white);line(x-3,415,x+3,433,white);
                line(x+3,433,x+6,424,white);line(x+6,424,x+11,424,white);
            }
            if(i==4)for(int j=0;j<3;j++){line(x-10,416+8*j,x+10,416+8*j,white);dot(x+5-(j%2)*10,416+8*j,3,white);}
            txt(x,449,i==0?"总览":i==1?"任务":i==3?"分析":"控制",14,white,1);
        }
    }
};
}

int formatReply(char* dst,size_t capacity,Out topic,int value){
    if(topic==Out::Hello)return std::snprintf(dst,capacity,"ORBIT C157 2 %d\n",value);
    if(topic==Out::Applied)return std::snprintf(dst,capacity,"ORBIT ACK %d\n",value);
    if(topic==Out::Control){static int seq=0;int op=value/100,idx=value%100;return std::snprintf(dst,capacity,"C1 %d %d %d\n",++seq,op,idx);}
    return std::snprintf(dst,capacity,"ORBIT %d %d\n",int(topic),value);
}
bool App::init(P* pixels,P* paper,Output cb){
    frame=pixels;wall=paper;output=cb;
    if(!frame||!wall)return false;
    Graphics{wall}.wallpaper();
    seed();return true;
}
void App::seed(){
    sim=900;size=7;pin=selected=logN=offset=historyOffset=0;filter=-1;
    frozen=longTest=resetSlots=snapshot=false;mic=0;window=15;answer=-1;page=Home;lastTick=now;
    jobs[0]={0,Run,"排查 C152 语音断连",{"读取设备心跳","对齐 Bridge 时间线","核对开麦确认","分析音频上行队列","运行协议回归测试"},3,5,498,12,sim+30};
    jobs[1]={1,Wait,"确认语音测试范围",{"整理复现步骤","选择测试范围","生成验收清单"},1,3,232,3,0};
    jobs[2]={2,Run,"整理设备日志",{"筛选启动记录","提取设备心跳","汇总重连次数","生成日志摘要"},2,4,182,5,sim+20};
    jobs[3]={0,Fail,"同步运行记录",{"检查本地文件","等待连接恢复","同步运行记录"},1,3,15,1,0};
    jobs[4]={1,Done,"归纳界面反馈",{"整理反馈"},1,1,89,1,0};
    jobs[5]={2,Done,"比对固件版本",{"完成比对"},1,1,56,3,0};
    jobs[6]={0,Done,"检查音频格式",{"完成检查"},1,1,67,2,0};
    record(6,"检查音频格式",798);record(5,"比对固件版本",644);record(4,"归纳界面反馈",571);
    record(0,"读取设备心跳",495);record(0,"对齐 Bridge 时间线",417);
    record(1,"整理复现步骤",235);record(2,"筛选启动记录",182);
    record(0,"核对开麦确认",126);record(3,"模拟连接超时",102);
    record(1,"等待确认测试范围",77);record(2,"提取设备心跳",44);record(0,"分析音频上行队列",12);
    dirty=true;
}
void App::record(int id,const char* msg,int age){
    for(int i=std::min(logN,47);i>0;i--)log[i]=log[i-1];
    log[0]={sim-unsigned(age),id,msg};if(logN<48)logN++;
    dirty=true;
}
int App::count(int s) const{
    int n=0;for(int i=0;i<size;i++)if(s<0||jobs[i].state==s)n++;return n;
}
int App::matching(int *ids) const{
    int n=0;for(int i=0;i<size;i++)if(filter<0||filter==jobs[i].state)ids[n++]=i;
    return n;
}
int App::other(int n) const{
    for(int i=0;i<size;i++)if(i!=pin&&n--==0)return i;
    return -1;
}
const char* App::activity(int i) const{
    auto &j=jobs[i];
    if(live)return j.steps[0];
    if(j.state==Fail)return "连接超时，可重试";
    if(j.state==Stopped)return "已停止此次任务";
    return j.completed>=j.total?"所有步骤已完成":j.steps[j.completed];
}
void App::toast(const char* msg){notice=msg;noticeAt=now;dirty=true;}
void App::go(Page dest){
    if(dest!=Voice&&mic)voiceStop();
    inspectAt=0;page=dest;notice=nullptr;dirty=true;

}
void App::open(int index){
    if(index<0||index>=size)return;
    back=page;selected=index;go(Detail);
}
void App::setPin(int index){
    if(index<0||index>=size)return;
    pin=index;go(Home);toast("已设为主任务");
}
void App::setStatus(Status state,const char *msg){
    if(live)return;
    auto &j=jobs[selected];j.state=state;j.next=sim+15;
    record(selected,msg);toast(msg);
}
void App::network(Link next){
    if(link==next)return;
    if(link==Link::USB&&next!=Link::USB&&!live)netPage=true;
    link=next;dirty=true;
    if(live&&link!=Link::Online&&link!=Link::USB){
        lost=true;voiceStop();inspectAt=0;
    }
}
void App::advance(){
    if(!live&&(frozen||netPage))return;
    sim++;
    for(int i=0;i<size;i++){
        auto& j=jobs[i];
        if(j.state!=Run||live)continue;
        j.elapsed++;
        if(sim>=j.next){
            j.completed++;j.calls++;j.next=sim+20;
            if(j.completed==j.total)j.state=Done;
            record(i,activity(i));
        }
    }
    dirty=true;
}
void App::voiceStop(){
    if(mic&&output)output(Out::Silence,pin);
    mic=0;answer=-1;cancelGesture=false;dirty=true;
}
void App::voiceStart(){
    if(mic){voiceStop();return;}
    if(lost){toast("连接已断开");return;}
    notice=nullptr;answer=-1;phaseAt=now;mic=1;dirty=true;
}
void App::navigate(int dir){
    if(page<=Control)go(Page((int(page)+dir+5)%5));
}
void App::drag(int dx,int dy){
    if(netPage)return;
    if(std::abs(dx)>std::abs(dy)){
        if(dx>0&&page==Detail)go(back);
        else if(dx>0&&page==Confirm)go(Detail);
        else if(dx>0&&page==History)go(previous);
        else navigate(dx<0?1:-1);
    }else{
        int direction=dy<0?1:-1;
        if(page==Queue)offset=bound(offset+direction*4,0,(std::max(0,count(filter)-1)/4)*4);
        else if(page==History)historyOffset=bound(historyOffset+direction*5,0,(std::max(0,logN-1)/5)*5);
        else if(page==Home&&dy<0){filter=-1;offset=0;go(Queue);}
        else if(page==Detail&&dy>0)go(back);
    }
    dirty=true;
}
void App::touch(int x,int y){
    if(netPage){
        if(y>387){netPage=false;go(Home);}
        return;
    }
    if(page<=Control&&link!=Link::USB&&y<60&&x>=120&&x<255){
        voiceStop();netPage=true;dirty=true;return;
    }
    auto showHistory=[&]{previous=page;historyOffset=0;go(History);};
    if(page<=Control&&y>=398){
        int dest=bound((x-20)/88,0,4);
        if(dest==Queue){filter=-1;offset=0;}
        go(Page(dest));return;
    }
    if(page<=Control&&y<62&&x>402){showHistory();return;}
    if(page>=Detail&&y<69&&x<88){
        if(page==Confirm)go(Detail);
        else if(page==History)go(previous);
        else go(back);
        return;
    }
    if(page==Home){
        if(y>=64&&y<212)open(pin);
        else if(y>=218&&y<320){
            int id=other(x>239);
            if(id>=0)open(id);else if(x>239)showHistory();else go(Analysis);
        }else if(y>=330&&y<398){filter=x<165?Run:x<316?(!count(Wait)&&count(Fail)?Fail:Wait):Done;offset=0;go(Queue);}
    }else if(page==Queue){
        if(y>=64&&y<111){
            filter=bound((x-16)/90,0,4)-1;offset=0;
        }else if(y>=114&&y<390){
            int ids[capacity];int n=matching(ids),index=offset+(y-114)/69;
            if(index<n)open(ids[index]);
        }
    }else if(page==Detail){
        auto &j=jobs[selected];
        if(y>=337&&y<393&&live){
            if(x<240)go(Analysis);
            else if(lost)toast("连接已断开");
            else if(output&&!inspectAt){
                inspectAt=now;output(Out::Inspect,selected);toast("正在请求电脑打开详情");
            }
            return;
        }
        if(y>=337&&y<393&&!live){
            if(j.state==Wait){
                longTest=x>239;j.steps[1]=longTest?"加入长时间聆听":"只测短句";
                j.completed=2;setStatus(Run,j.steps[1]);
            }else if(j.state==Run||j.state==Paused){
                if(x>239)go(Confirm);
                else if(j.state==Run){setStatus(Paused,"已暂停任务");if(live&&!lost&&output)output(Out::Control,100+selected);}
                else {setStatus(Run,"任务已继续");if(live&&!lost&&output)output(Out::Control,200+selected);}
            }else if(j.state==Fail||j.state==Stopped){
                if(j.state==Stopped)j.completed=j.elapsed=0;
                setStatus(Run,"已重新排队");
            }
        }else if(y>=405){if(x<240)setPin(selected);else go(back);}
    }else if(page==Confirm){
        if(y>=298&&y<372){
            go(Detail);
            if(x>239&&(jobs[selected].state==Run||jobs[selected].state==Paused)){setStatus(Stopped,"已取消任务");if(live&&!lost&&output)output(Out::Control,300+selected);}
        }
    }else if(page==Analysis){
        if(y>=66&&y<234){window=window==15?30:window==30?60:15;}
        else if(y>=246&&y<392){
            if(y<319)showHistory();
            else {filter=x<240?Fail:Paused;offset=0;go(Queue);}
        }
    }else if(page==History){
        if(y>=72&&y<423){
            int i=historyOffset+(y-72)/70;
            if(i<logN)open(log[i].task);
        }else if(y>=424)drag(0,x<240?100:-100);
    }else if(page==Voice){
        if(y>=322&&y<387){
            if(x>240){filter=answer<0?Wait:answer;offset=0;go(Queue);}
            else if(mic)voiceStop();else {notice=nullptr;answer=-1;phaseAt=now;mic=3;if(live&&!lost&&!muted&&output)output(Out::Speak,pin);}
        }else if(y>=80&&y<307)toast(live?"长按松开后，对电脑说话":"按住声球，松开查询");
    }else if(page==Control){
        if(y>=125&&y<183){muted=!muted;if(muted)voiceStop();}
        else if(y>=196&&y<252){
            if(!live)frozen=!frozen;else toast("电脑任务只读");
        }else if(y>=262&&y<320)showHistory();
        else if(y>=332&&y<388){
            if(!live||lost){live=lost=false;seed();toast("已重置演示");}else toast("请先在电脑端断开同步");
        }
    }
}
bool App::tick(uint32_t ms,bool pressed,int x,int y){
    now=ms;
    if(!lastTick)lastTick=now;
    if(now-lastTick>=1000){lastTick=now;advance();}
    if(live&&!lost&&now-lastPacket>5500){lost=true;inspectAt=0;voiceStop();toast("同步中断，保留最后状态");}
    if(pressed&&!down){
        down=true;dirty=true;held=false;x0=lastX=x;y0=lastY=y;pressedAt=now;
    }
    if(pressed&&down){
        if(x!=lastX||y!=lastY||(!held&&now-lastDraw>=50&&now-pressedAt<500))dirty=true;
        lastX=x;lastY=y;
        if(!netPage&&!held&&now-pressedAt>=450&&std::abs(x-x0)<25&&std::abs(y-y0)<25){
            if(page==Home&&y0>=64&&y0<320){
                held=true;setPin(y0<213?pin:other(x0>239));
            }else if(page==Queue&&y0>=114&&y0<390){
                int ids[capacity],n=matching(ids),idx=offset+(y0-114)/69;
                if(idx<n){held=true;setPin(ids[idx]);}
            }else if(page==Voice&&y0>=80&&y0<306){
                held=true;voiceStart();
            }
        }
        if(mic==1)cancelGesture=y0-y>64;
    }
    if(!pressed&&down){
        down=false;dirty=true;
        if(held&&mic==1){
            if(cancelGesture){voiceStop();toast("已撤回语音查询");}
            else {mic=2;phaseAt=now;if(live&&output)output(muted?Out::QuietAsk:Out::Ask,pin);}
        }else if(!held){
            int dx=lastX-x0,dy=lastY-y0;
            if(std::max(std::abs(dx),std::abs(dy))>=43)drag(dx,dy);
            else if(page==Voice&&mic&&y0<310&&y0>65)voiceStop();
            else touch(x0,y0);
        }
    }
    if(inspectAt&&now-inspectAt>2500){inspectAt=0;toast("电脑未响应，请检查连接");}
    if(mic==2&&now-phaseAt>(live?12000u:650u)){
        if(live){voiceStop();toast("未收到电脑端语音结果");}
        else {mic=3;phaseAt=now;}
    }
    if(mic==3&&now-phaseAt>6500){voiceStop();}
    if(mic&&now-lastDraw>=65)dirty=true;
    if(notice&&now-noticeAt>1700){dirty=true;notice=nullptr;}
    if(!dirty)return false;
    dirty=false;lastDraw=now;render();
    return true;
}
const char* App::pageName()const{return pages[page];}
void App::trace()const{
    std::printf("page=%s pin=%d selected=%d status=%s filter=%d offset=%d mic=%d live=%d lost=%d running=%d waiting=%d failed=%d total=%d range=%d history=%d frozen=%d muted=%d step=%d events=%d snap=%d answer=%d\n",
        pageName(),pin,selected,status[jobs[selected].state],filter,offset,mic,live,lost,count(Run),count(Wait),count(Fail),size,window,historyOffset,frozen,muted,jobs[pin].completed,logN,snapshot,answer);
    std::fflush(stdout);
}
// Only complete, range-checked snapshots replace the active view.
// O1 N [state,done,total,tools,activity] ...; no commands, paths or replies.
void App::receive(char c){
    if(c=='\n'){
        if(!discard&&used){input[used]=0;packet();}
        discard=false;used=0;return;
    }
    if(c=='\r')return;
    if(unsigned(c)<32||unsigned(c)>126||used>=sizeof(input)-1)discard=true;
    if(!discard)input[used++]=c;
}
void App::packet(){
    if(live&&inspectAt&&!std::strcmp(input,"D1 OK")){
        inspectAt=0;toast("已在电脑打开任务详情");return;
    }
    if(live&&inspectAt&&!std::strcmp(input,"D1 NO")){
        inspectAt=0;toast("请先关闭电脑端弹窗");return;
    }
    if(!std::strcmp(input,"O1 RESET")){resetSlots=true;return;}
    if(live&&mic==2){
        const char* replies[]={"V1 OK","V1 RUN","V1 WAIT","V1 DONE","V1 FAIL"};
        for(int i=0;i<5;i++)if(!std::strcmp(input,replies[i])){
            answer=i-1;mic=3;phaseAt=now;dirty=true;return;
        }
    }
    if(live&&mic==2&&!std::strcmp(input,"V1 NO")){voiceStop();toast("电脑端未识别语音");return;}
    if(!std::strcmp(input,"O1 OFF")&&live){lost=true;inspectAt=0;voiceStop();toast("已停止同步");return;}
    // H1 checks only the transport. It cannot renew task freshness or change screens.
    bool probe=!std::strncmp(input,"H1 ",3);
    bool isStatic=input[0]=='S',v2=input[1]=='2';
    if(!probe&&((!isStatic&&input[0]!='O')||(!v2&&input[1]!='1')||input[2]!=' '))return;
    const char *s=input+3;
    auto number=[&](char after,int maximum){
        if(*s<'0'||*s>'9')return -1;
        int v=0;
        while(*s>='0'&&*s<='9'){
            v=v*10+(*s++-'0');if(v>maximum)return -1;
        }
        if(*s!=after)return -1;
        if(after)++s;
        return v;
    };
    // Limit to eight digits to prevent int overflow while parsing.
    if(probe){
        int token=number('\0',99999999);
        if(token>0&&output)output(Out::Hello,token);
        return;
    }
    int ticket=v2?number(' ',99999999):0;
    if(v2&&ticket<1)return;
    int n=number(' ',capacity);if(n<1)return;
    Task next[capacity]{};
    for(int i=0;i<n;i++){
        int st=number(',',6),done=number(',',999),total=number(',',999),calls=number(',',99999);
        int a=number(i==n-1?'\0':' ',10);
        if(st<0||done<0||total<done||calls<0||a<0)return;
        next[i]={0,Status(st),aliases[i],{tags[a]},done,total,0,calls,0};
    }
    bool first=!live||resetSlots||snapshot!=isStatic;
    resetSlots=false;snapshot=isStatic;
    if(first){
        netPage=false;voiceStop();logN=pin=selected=offset=historyOffset=0;filter=-1;frozen=false;live=true;go(Home);
    }
    if(n!=size){logN=0;pin=selected=offset=historyOffset=0;go(Home);}
    size=n;
    for(int i=0;i<n;i++){
        auto& t=jobs[i];
        if(first||t.steps[0]!=next[i].steps[0]||t.state!=next[i].state||t.completed!=next[i].completed||t.calls!=next[i].calls||t.total!=next[i].total)
            record(i,next[i].steps[0]);
        t=next[i];
    }
    if(lost){notice=nullptr;}lastPacket=now;lost=false;dirty=true;
    if(v2&&output)output(Out::Applied,ticket);
}
void App::render(){
    std::memcpy(frame,wall,side*side*sizeof(P));
    Graphics g{frame};char buf[100];auto &primary=jobs[pin];
    if(netPage){
        const char* title[]={"USB 同步","正在启动无线模块","请检查无线模块","正在连接路由器","未连上路由器","无线认证失败","等待电脑连接","正在配对","已连接电脑","请重新配对"};
        const char* hint[]={"使用左侧数据口","初始化 A172 及 SDIO","断电检查 A172 模块与固件","正在获取局域网地址","检查 2.4 GHz 网络和信号","请用 USB 重新设置网络","检查电脑地址、密钥和 8732 端口","正在验证本机密钥","请在电脑打开看板并选择任务文件","请用 USB 重新设置网络"};
        g.txt(24,37,"无线连接",28);
        g.txt(453,38,"CoreP4X  ·  A172",14,soft,2);
        g.glass(16,76,448,289,32);
        int k=int(link);bool online=link==Link::Online;
        bool joined=online||link==Link::Waiting||link==Link::Securing||link==Link::BadKey;
        for(int i=0;i<3;i++){
            int x=92+i*148;bool ok=i==0?(joined||link==Link::Joining||link==Link::AuthFail||link==Link::NoAP):i==1?joined:online;
            if(i<2)g.line(x+28,145,x+120,145,soft);
            g.ring(x,145,19,ok?1.0f:0.f,4);
            std::snprintf(buf,sizeof(buf),"%d",i+1);
            g.txt(x,145,buf,17,ok?mint:soft,1);
            g.txt(x,191,i==0?"无线模块":i==1?"路由器":"电脑",14,ok?mint:soft,1);
        }
        g.txt(240,256,title[k],22,white,1);
        g.txt(240,308,online&&live&&!lost?"正在同步任务，点下方返回":hint[k],17,soft,1);
        g.button(16,389,448,68,live?"返回任务看板":"先看本地演示",true);
        return;
    }
    auto elapsed=[&](const Task &j){
        if(live)std::snprintf(buf,sizeof(buf),"%d 次调用",j.calls);
        else std::snprintf(buf,sizeof(buf),"%02d:%02d",j.elapsed/60,j.elapsed%60);
        return buf;
    };
    auto backBtn=[&]{
        g.glass(17,13,49,42,21);g.line(44,26,36,34,white);g.line(36,34,44,42,white);
    };
    if(page==Queue&&offset>=count(filter))offset=0;
    if(page<=Control){
        g.txt(22,33,pages[page],28);
        int x=page==Home?122:151;
        g.glass(x,17,96,32,16);g.dot(x+14,33,4,lost?colors[Fail]:live?mint:rgb(0xeac6ff));
        g.txt(x+55,33,live?(lost?"同步中断":snapshot?"文件快照":link==Link::USB?"USB 同步":"Wi-Fi 同步"):frozen?"暂停演示":"演示",14,white,1);
        if(page==Queue){
            std::snprintf(buf,sizeof(buf),"%d / %d 页",offset/4+1,std::max(1,(count(filter)+3)/4));
        }else std::snprintf(buf,sizeof(buf),"%d 条动态",logN);
        g.txt(390,34,buf,14,white,2);
        g.glass(407,12,48,44,22);g.ring(431,34,10,1,2);g.line(431,28,431,34,white);g.line(431,34,436,37,white);
        g.dock(page);
    }else{
        backBtn();g.txt(82,33,pages[page],22);
        if(live)g.txt(450,34,lost?"同步中断":snapshot?"文件快照":"电脑只读",14,soft,2);
        else g.txt(450,34,"演示",14,soft,2);
    }
    if(page==Home){
        g.glass(16,65,448,144,28);
        g.tile(55,104,primary.agent);g.txt(84,104,agents[primary.agent],17);g.state(235,104,primary.state);
        g.txt(36,149,primary.title,22);
        g.txt(36,181,activity(pin),14,soft);
        g.txt(313,181,elapsed(primary),14,soft,2);
        int perc=primary.total?primary.completed*100/primary.total:0;
        g.ring(392,137,47,primary.total?perc*.01f:0);
        if(primary.total)std::snprintf(buf,sizeof(buf),"%d%%",perc);
        else std::snprintf(buf,sizeof(buf),"%d",primary.calls);
        g.txt(392,128,buf,primary.total?28:22,white,1);
        if(primary.total)std::snprintf(buf,sizeof(buf),"%d/%d 步",primary.completed,primary.total);
        else std::snprintf(buf,sizeof(buf),"工具调用");
        g.txt(392,156,buf,14,soft,1);
        for(int k=0;k<2;k++){
            int i=other(k),x=16+k*229;
            g.glass(x,220,219,100);
            if(i<0){
                if(!k)std::snprintf(buf,sizeof(buf),"%d 次",primary.calls);
                else std::snprintf(buf,sizeof(buf),"%d 条",logN);
                g.txt(x+109,254,buf,22,k?mint:blue,1);
                g.txt(x+109,291,k?"查看动态记录":"工具调用统计",14,soft,1);continue;
            }
            auto &j=jobs[i];
            g.tile(x+31,249,j.agent);g.txt(x+55,249,agents[j.agent],j.agent?17:14);
            g.state(x+171,249,j.state);g.txt(x+16,288,j.title,17);
            if(j.total){
                g.box(x+16,306,187,5,2,soft,soft,75);
                g.box(x+16,306,j.completed*187/j.total,5,2,colors[j.state],colors[j.state]);
            }
        }
        g.glass(16,331,448,61);
        for(int i=0;i<3;i++){
            int x=42+i*149;
            int category=i==1&&!count(Wait)&&count(Fail)?Fail:i;
            g.dot(x,361,5,colors[category]);std::snprintf(buf,sizeof(buf),"%d",count(category));
            g.txt(x+16,361,buf,22);g.txt(x+45,361,status[category],17);
            if(i)g.box(x-26,346,1,29,0,white,white,70);
        }
    }else if(page==Queue){
        int ids[capacity],n=matching(ids);if(offset>=n)offset=0;
        g.glass(16,65,448,42,21);
        for(int i=0;i<5;i++){
            int x=18+89*i;
            if(filter==i-1)g.glass(x,68,88,36,18,true);
            std::snprintf(buf,sizeof(buf),"%s %d",i?status[i-1]:"全部",count(i-1));
            g.txt(x+44,86,buf,14,white,1);
        }
        if(!n)g.txt(240,220,"当前状态没有任务",17,soft,1);
        for(int k=0;k<4&&offset+k<n;k++){
            int i=ids[k+offset],y=114+k*69;auto &j=jobs[i];
            g.glass(16,y,448,63,20);
            g.tile(52,y+31,j.agent);g.txt(83,y+19,j.title,17);g.txt(83,y+43,activity(i),14,soft);
            g.state(403,y+31,j.state);
            if(i==pin)g.dot(452,y+31,3,blue);
        }
    }else if(page==Detail){
        auto &j=jobs[selected];
        g.glass(16,72,448,247,28);g.tile(53,107,j.agent);g.txt(84,107,j.title,22);g.state(406,107,j.state);
        if(live){
            g.txt(39,159,activity(selected),22);
            std::snprintf(buf,sizeof(buf),"已完成 %d / %d 步    工具调用 %d 次",j.completed,j.total,j.calls);
            if(!j.total)std::snprintf(buf,sizeof(buf),"无计划数据    工具调用 %d 次",j.calls);
            g.txt(39,209,buf,17,soft);
            g.txt(39,268,"任务由电脑管理，设备端仅查看",17,soft);
            g.button(16,337,218,54,"查看运行分析");
            g.button(246,337,218,54,"电脑看详情",!lost);
        }else{
            for(int i=0;i<j.total;i++){
                int y=150+i*34;P c=i<j.completed?mint:i==j.completed?colors[j.state]:soft;
                g.dot(50,y,5,c);g.txt(70,y,j.steps[i],17,c);
            }
            if(j.state==Wait){
                g.button(16,337,218,54,"只测短句",true);
                g.button(246,337,218,54,"加入长时聆听");
            }else if(j.state==Run||j.state==Paused){
                g.button(16,337,218,54,j.state==Run?"暂停任务":"继续任务",true);
                g.button(246,337,218,54,"取消任务");
            }else if(j.state!=Done){
                if(j.state==Fail)g.txt(35,279,activity(selected),14,colors[j.state]);
                g.button(16,337,448,54,j.state==Fail?"从失败处重试":"重新开始",true);
            }else g.txt(240,365,"所有步骤已完成",17,mint,1);
        }
        g.button(16,405,218,57,selected==pin?"主任务首页":"置顶到首页");
        g.button(246,405,218,57,"返回");
    }else if(page==Confirm){
        g.glass(16,106,448,299,32);
        g.txt(240,162,"确定停止此任务？",22,white,1);
        g.txt(240,210,jobs[selected].title,17,soft,1);
        g.txt(240,253,"只影响这项演示任务",14,soft,1);
        g.button(36,301,195,58,"继续保留",true);g.button(249,301,195,58,"确认取消");
    }else if(page==Voice){
        g.glass(16,66,448,245);
        g.voiceOrb(240,139,52,mic==1||mic==3?int(now/50):-1);
        const char* msg=mic==1?(cancelGesture?"松开撤回":live?"松开后说话，上滑撤回":"松开查询，上滑撤回"):mic==2?"请对电脑说出问题":mic==3?(answer<0?"主任务进度":"查询结果"):live?"长按声球，松开后说话":"按住声球询问进度";
        g.txt(240,222,msg,22,white,1);
        if(mic==3){
            std::snprintf(buf,sizeof(buf),"%s  ·  %s",agents[primary.agent],activity(pin));
            if(answer>=0)std::snprintf(buf,sizeof(buf),"%d 项任务%s",count(answer),status[answer]);
            else if(live)std::snprintf(buf,sizeof(buf),"%s  ·  %s",primary.title,activity(pin));
            g.txt(240,269,buf,17,mint,1);
        }else g.txt(240,269,live?"使用电脑麦克风，需浏览器授权":"演示固定问句，不采集录音",14,soft,1);
        g.button(16,328,218,59,mic?"停止回应":"查看摘要",true);
        g.button(246,328,218,59,answer<0?"待确认事项":"查看相关任务");
    }else if(page==Analysis){
        g.glass(16,66,448,168);int bins[26]{},peak=1,total=0;
        for(int i=0;i<logN;i++){
            int age=(sim-log[i].when)*26/(window*60);
            if(age<26){peak=std::max(peak,++bins[25-age]);total++;}
        }
        g.txt(35,97,"活动频率",17);
        std::snprintf(buf,sizeof(buf),"近 %d 分钟  ·  %d 条动态",window,total);
        g.txt(443,97,buf,14,soft,2);
        for(int i=0;i<26;i++){
            int height=4+bins[i]*79/peak;
            g.box(36+i*16,211-height,10,height,4,blue,rgb(0x8878ff));
        }
        int calls=0;for(int i=0;i<size;i++)calls+=jobs[i].calls;
        const char* label[]={"工具调用","动态记录","异常任务","暂停任务"};
        int value[]={calls,logN,count(Fail),count(Paused)};
        for(int i=0;i<4;i++){
            int x=16+i%2*229,y=246+i/2*75;g.glass(x,y,219,68,21);
            g.txt(x+17,y+34,label[i],17);std::snprintf(buf,sizeof(buf),"%d",value[i]);
            g.txt(x+196,y+34,buf,22,white,2);
        }
    }else if(page==Control){
        g.txt(29,88,live?"只读同步，不接收电脑命令":"左右滑动切页，长按卡片置顶",17,soft);
        const char *label[]={muted?"电脑播报：关闭":"电脑播报：开启",live?"电脑任务只读":frozen?"恢复演示计时":"暂停演示计时","查看动态记录",live&&!lost?"已连接电脑":lost?"返回演示模式":"重置演示任务"};
        for(int i=0;i<4;i++)g.button(16,126+i*69,448,55,label[i],i==3);
    }else if(page==History){
        for(int k=0;k<5&&k+historyOffset<logN;k++){
            auto e=log[k+historyOffset];int y=72+k*70;
            g.glass(16,y,448,63,20);
            if(e.task>=size)continue;
            auto &j=jobs[e.task];g.tile(50,y+31,j.agent);g.txt(82,y+20,j.title,14,soft);
            g.txt(82,y+43,e.message,17);
            std::snprintf(buf,sizeof(buf),"%u 秒前",unsigned(sim-e.when));
            g.txt(442,y+31,buf,14,soft,2);
        }
        g.button(16,425,218,44,"上一页");g.button(246,425,218,44,"下一页");
    }
    if(notice){
        g.box(0,0,480,62,0,ink,ink);
        g.box(14,8,452,47,23,rgb(0x385785),rgb(0x1b3461),250,80);
        g.txt(240,31,notice,17,mint,1);
    }
    if(down&&!held){
        int r=14+int(std::min(450u,unsigned(now-pressedAt)))/30;
        g.box(lastX-r,lastY-r,2*r,2*r,r,white,blue,70,120);
        if((page==Voice||page==Queue||page==Home)&&y0>65&&y0<390&&now-pressedAt>95
             &&std::abs(lastX-x0)<25&&std::abs(lastY-y0)<25){
            g.ring(lastX,lastY,r,std::min(1.f,(now-pressedAt)/450.f),3);
        }
    }
}
}
