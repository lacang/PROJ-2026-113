#pragma once
#include <cstdint>
#include "wire.h"
#include <cstddef>

namespace orbit {
constexpr int side=480, capacity=8;
enum Status {Run,Wait,Done,Fail,Paused,Stopped,Idle};
enum Page {Home,Queue,Voice,Analysis,Control,Detail,Confirm,History};
enum class Out {Ask, Speak, Silence, QuietAsk, Inspect, Hello, Applied, Control};
using Output=void(*)(Out,int);
int formatReply(char *dst,size_t capacity,Out topic,int value);
struct Task {
    int agent;
    Status state;
    const char* title;
    const char* steps[5];
    int completed,total,elapsed,calls;
    unsigned next;
};
struct Event { unsigned when; int task; const char *message; };
class App {
public:
    bool init(uint16_t* pixels,uint16_t* paper,Output cb);
    bool tick(uint32_t ms,bool pressed,int x,int y);
    void receive(char byte);
    void network(Link link);
    const char* pageName() const;
    void trace() const;
private:
    uint16_t *frame=nullptr,*wall=nullptr;
    Output output=nullptr;
    Task jobs[capacity]{};
    Event log[48]{};
    int size=0,logN=0,pin=0,selected=0,filter=-1,offset=0,historyOffset=0;
    Page page=Home,back=Home,previous=Home;
    bool frozen=false,muted=false,down=false,held=false,dirty=true,live=false,lost=false;
    Link link=Link::USB;
    bool netPage=false;
    bool cancelGesture=false,longTest=false,snapshot=false,resetSlots=false;
    int x0=0,y0=0,lastX=0,lastY=0,mic=0,window=15,answer=-1;
    uint32_t inspectAt=0,pressedAt=0,now=0,lastTick=0,sim=900,lastDraw=0,noticeAt=0,phaseAt=0,lastPacket=0;
    const char* notice=nullptr;
    char input[440]{};
    size_t used=0;
    bool discard=false;
    void seed();
    void record(int id,const char* label,int age=0);
    void toast(const char* label);
    void go(Page dest);
    void open(int index);
    void setPin(int index);
    void setStatus(Status state,const char* label);
    void touch(int x,int y);
    void drag(int dx,int dy);
    void navigate(int dir);
    void voiceStart();
    void voiceStop();
    void advance();
    void packet();
    void render();
    int matching(int *ids) const;
    int count(int status) const;
    int other(int n) const;
    const char* activity(int id) const;
};
}
