"""Exact-source diagnostic Symfony vendor patch, never used for RPS selection."""
import contextlib,hashlib,json,pathlib,subprocess
def replace(s,old,new):
    if s.count(old)!=1:raise RuntimeError('F0 source mismatch: '+old[:160])
    return s.replace(old,new)
def wrap(s,statement,slot):
    # Timers wrap existing statements with finally, including exceptions.
    return replace(s,statement,"$__tensei_t = hrtime(true); try { "+statement+" } finally { if (\\function_exists('tensei_f0_add')) \\tensei_f0_add("+str(slot)+", hrtime(true)-$__tensei_t); }")
def method_wrap(s,signature,slot):
    # Locate method terminator with pinned Symfony formatting, not PHP regex parsing.
    a=s.index(signature);start=s.index("\n    {\n",a)+len("\n    {\n")
    end=s.index("\n    }\n",start)
    return s[:start]+"        $__tensei_method_t=hrtime(true); try {\n"+s[start:end]+"\n        } finally { if (\\function_exists('tensei_f0_add')) \\tensei_f0_add("+str(slot)+",hrtime(true)-$__tensei_method_t); }"+s[end:]
@contextlib.contextmanager
def patched(app,out,php):
    root=pathlib.Path(app)/'vendor/symfony/http-kernel'
    installed=json.loads((pathlib.Path(app)/'vendor/composer/installed.json').read_text())
    packages=installed if isinstance(installed,list) else installed['packages']
    assert next(p for p in packages if p['name']=='symfony/http-kernel')['version'].lstrip('v')=='8.2.1'
    files={root/'HttpKernel.php':None,root/'Kernel.php':None,root/'EventListener/RouterListener.php':None}
    originals={p:p.read_bytes() for p in files}
    try:
        p=root/'HttpKernel.php';s=originals[p].decode()
        for stmt,slot in [
            ('$this->dispatcher->dispatch($event, KernelEvents::REQUEST);',3),
            ('$this->dispatcher->dispatch($event, KernelEvents::CONTROLLER);',6),
            ('$arguments = $this->argumentResolver->getArguments($request, $controller, $event->getControllerReflector());',7),
            ('$this->dispatcher->dispatch($event, KernelEvents::CONTROLLER_ARGUMENTS);',8),
            ('$response = $controller(...$arguments);',9),
            ('$this->dispatcher->dispatch($event, KernelEvents::RESPONSE);',10),
            ('$this->dispatcher->dispatch(new FinishRequestEvent($this, $request, $type, $controllerMetadata), KernelEvents::FINISH_REQUEST);',11),
            ('$this->dispatcher->dispatch($event, KernelEvents::VIEW);',14),
        ]:s=wrap(s,stmt,slot)
        old='if (false === $controller = $this->resolver->getController($request)) {'
        s=replace(s,old,'$__tensei_t=hrtime(true); try { $controller=$this->resolver->getController($request); } finally { if (\\function_exists('tensei_f0_add')) \\tensei_f0_add(5,hrtime(true)-$__tensei_t); }\n        if (false === $controller) {')
        files[p]=s
        p=root/'Kernel.php';files[p]=method_wrap(originals[p].decode(),'public function boot(): void',2)
        p=root/'EventListener/RouterListener.php';files[p]=method_wrap(originals[p].decode(),'public function onKernelRequest(RequestEvent $event): void',4)
        provenance={}
        for p,s in files.items():
            p.write_text(s);subprocess.run([php,'-n','-l',str(p)],check=True)
            provenance[str(p.relative_to(root))]={'original':hashlib.sha256(originals[p]).hexdigest(),'profile':hashlib.sha256(p.read_bytes()).hexdigest()}
        (out/'f0-vendor-sha256.json').write_text(json.dumps(provenance,indent=2))
        yield
    finally:
        for p,data in originals.items():p.write_bytes(data)
