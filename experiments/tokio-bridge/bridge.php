<?php
declare(strict_types=1);
final class TokioProbe {
    private FFI $ffi;
    private $handle=null;
    private $stream=null;
    private $id;
    private $len;
    private $buf;
    private int $next=0;
    public function __construct(int $port,int $cap){
        $this->ffi=FFI::cdef('typedef struct Broker Broker;
            Broker *saker_probe_new(unsigned int port,unsigned int cap);
            int saker_probe_fd(Broker *b);
            int saker_probe_submit(Broker *b,unsigned long long id,const char *payload,unsigned int len);
            int saker_probe_take(Broker *b,unsigned long long *id,char *out,unsigned int cap,unsigned int *len);
            int saker_probe_pending(Broker *b);
            void saker_probe_free(Broker *b);','/broker/libsaker_tokio_probe.so');
        $this->handle=$this->ffi->saker_probe_new($port,$cap);
        if(FFI::isNull($this->handle))throw new RuntimeException('broker creation failed');
        try{
            $fd=$this->ffi->saker_probe_fd($this->handle);
            if($fd<0)throw new RuntimeException('notification fd');
            $this->stream=fopen('php://fd/'.$fd,'rb');
            if(!$this->stream||!stream_set_blocking($this->stream,false))throw new RuntimeException('notification stream');
            stream_set_read_buffer($this->stream,0);
            $this->id=$this->ffi->new('unsigned long long');
            $this->len=$this->ffi->new('unsigned int');
            $this->buf=$this->ffi->new('char[1024]');
        }catch(Throwable $e){$this->close();throw $e;}
    }
    public function stream(){return $this->stream;}
    public function submit(string $payload):int{
        $id=++$this->next;
        if($this->ffi->saker_probe_submit($this->handle,$id,$payload,strlen($payload))!==1)throw new RuntimeException('submit failed');
        return $id;
    }
    public function ready():array{
        $bytes=fread($this->stream,64);
        if($bytes===false||($bytes===''&&feof($this->stream)))throw new RuntimeException('notification closed');
        $out=[];
        for($j=0;$j<strlen($bytes);$j++){
            $status=$this->ffi->saker_probe_take($this->handle,FFI::addr($this->id),$this->buf,1024,FFI::addr($this->len));
            if($status!==1&&$status!==-2)throw new RuntimeException('invalid notification');
            $out[]=[(int)$this->id->cdata,$status===1?FFI::string($this->buf,(int)$this->len->cdata):null];
        }
        return $out;
    }
    public function pending():int{return $this->ffi->saker_probe_pending($this->handle);}
    public function close():void{
        if(is_resource($this->stream))fclose($this->stream);
        $this->stream=null;
        if($this->handle!==null&&!FFI::isNull($this->handle))$this->ffi->saker_probe_free($this->handle);
        $this->handle=null;
    }
    public function __destruct(){$this->close();}
}
