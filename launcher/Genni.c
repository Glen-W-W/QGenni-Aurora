/* Lanzador Win64 sin dependencias externas ni Python incrustado.
   Ejecuta el pythonw del entorno del proyecto y espera su cierre. */
typedef unsigned long DWORD;
typedef int BOOL;
typedef unsigned short WORD;
typedef unsigned short WCHAR;
typedef void *HANDLE;
typedef unsigned char BYTE;
#define IMPORT __declspec(dllimport)
#define WIN __stdcall
#define N 32768
#define INVALID_ATTR ((DWORD)-1)

typedef struct {
    DWORD cb; WCHAR *reserved, *desktop, *title;
    DWORD x,y,xsize,ysize,xcount,ycount,fill,flags;
    WORD show, reserved2; BYTE *reserved_ptr;
    HANDLE stdin_handle, stdout_handle, stderr_handle;
} STARTUP;
typedef struct { HANDLE process, thread; DWORD pid, tid; } PROCESS;
IMPORT DWORD WIN GetModuleFileNameW(HANDLE,WCHAR*,DWORD);
IMPORT DWORD WIN GetFileAttributesW(const WCHAR*);
IMPORT BOOL WIN CreateProcessW(const WCHAR*,WCHAR*,void*,void*,BOOL,DWORD,void*,const WCHAR*,STARTUP*,PROCESS*);
IMPORT DWORD WIN WaitForSingleObject(HANDLE,DWORD);
IMPORT BOOL WIN CloseHandle(HANDLE);
IMPORT void WIN ExitProcess(DWORD);
IMPORT HANDLE WIN CreateMutexW(void*,BOOL,const WCHAR*);
IMPORT DWORD WIN GetLastError(void);
IMPORT int WIN MessageBoxW(HANDLE,const WCHAR*,const WCHAR*,unsigned int);

static WCHAR folder[N], python[N], script[N], command[N];
static STARTUP startup;
static PROCESS process;

static int add(WCHAR *dst, const WCHAR *src) {
    unsigned i=0,j=0;
    while (i<N && dst[i]) ++i;
    while (src[j]) { if (i>=N-1) return 0; dst[i++]=src[j++]; }
    if (i>=N) return 0;
    dst[i]=0; return 1;
}
static void fail(const WCHAR *message) {
    MessageBoxW(0,message,L"Genni",0x10);
    ExitProcess(1);
}
static int exists(const WCHAR *path) {
    DWORD attr=GetFileAttributesW(path);
    return attr!=INVALID_ATTR && !(attr&0x10);
}
void entry(void) {
    HANDLE guard=CreateMutexW(0,0,L"Local\\QGenni_Desktop_Session_v18");
    DWORD err=GetLastError();
    if (!guard) fail(L"No se pudo reservar la sesión de Genni.");
    if (err==183) { MessageBoxW(0,L"Genni ya está abierta.",L"Genni",0x40); CloseHandle(guard); ExitProcess(0); }
    DWORD len=GetModuleFileNameW(0,folder,N);
    if (!len || len>=N) fail(L"No se encontró la carpeta del ejecutable.");
    while (len && folder[len-1]!=L'\\' && folder[len-1]!=L'/') --len;
    if (!len) fail(L"No se encontró la carpeta del ejecutable.");
    folder[len]=0;
    if (!add(python,folder) || !add(python,L".venv\\Scripts\\pythonw.exe") ||
        !add(script,folder) || !add(script,L"genni_gui.py")) fail(L"La ruta es demasiado larga.");
    if (!exists(python)) fail(L"Falta .venv\\Scripts\\pythonw.exe. Coloca Genni.exe dentro de PersonalAI, junto al entorno virtual existente.");
    if (!exists(script)) fail(L"Falta genni_gui.py. Extrae todos los archivos de la actualización en PersonalAI.");
    if (!add(command,L"\"") || !add(command,python) || !add(command,L"\" \"") || !add(command,script) || !add(command,L"\"")) fail(L"La ruta es demasiado larga.");
    startup.cb=sizeof(startup);
    if (!CreateProcessW(python,command,0,0,0,0,0,folder,&startup,&process)) fail(L"No se pudo abrir la interfaz de Genni. Verifica el entorno virtual.");
    CloseHandle(process.thread);
    WaitForSingleObject(process.process,0xffffffffUL);
    CloseHandle(process.process);
    CloseHandle(guard);
    ExitProcess(0);
}
