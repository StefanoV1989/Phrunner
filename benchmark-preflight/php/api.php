<?php
use App\Models\BenchUser;
use App\Http\Middleware\BenchPass;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Route;
Route::get('/ping', static fn() => response()->json(['ok'=>true]));
Route::get('/route/{id}', static fn(string $id) => response()->json((int)$id));
Route::get('/middleware', static fn() => response()->json(['ok'=>true]))
    ->middleware([BenchPass::class.':1',BenchPass::class.':2',BenchPass::class.':3']);
Route::get('/user', static function () {
    $u=BenchUser::query()->with(['roles','userType'])->findOrFail(1);
    return response()->json(['ok'=>true,'id'=>(int)$u->id]);
});
Route::get('/search', static function () {
    $rows=BenchUser::query()->where('name','like','%a%')->limit(25)->with(['roles','userType'])->get();
    return response()->json(['ok'=>true,'count'=>$rows->count()]);
});
Route::post('/crud', static function () {
    $id=random_int(1,PHP_INT_MAX);
    DB::transaction(static function () use ($id) {
        if (!DB::insert('INSERT INTO bench_writes (id, value) VALUES (?, 1)',[$id])) throw new RuntimeException('insert failed');
        $row=DB::selectOne('SELECT value FROM bench_writes WHERE id = ?',[$id]);
        if (!$row || (int)$row->value!==1) throw new RuntimeException('read failed');
        if (DB::update('UPDATE bench_writes SET value = 2 WHERE id = ?',[$id])!==1) throw new RuntimeException('update failed');
        if (DB::delete('DELETE FROM bench_writes WHERE id = ?',[$id])!==1) throw new RuntimeException('delete failed');
    });
    return response()->json(['ok'=>true]);
});
// Synthetic diagnostic only; timed routes and controller/model logic unchanged.
Route::match(['GET','POST'],'/__phrunner_probe', static function (\Illuminate\Http\Request $request) {
    $probe = DB::selectOne('SELECT @phrunner_probe AS value');
    $result = [
        'authorization'=>$request->bearerToken(),
        'query'=>$request->query('secret'),
        'body'=>$request->getContent(),
        'probe'=>$probe->value,
        'transaction'=>DB::transactionLevel(),
    ];
    if ($request->query('dirty') === '1') {
        DB::statement("SET @phrunner_probe = 'private-canary'");
        DB::beginTransaction();
        DB::insert('INSERT INTO bench_writes (id,value) VALUES (?,1)',[9223372036854775806]);
    }
    return response()->json($result);
});
Route::get('/__jit_status', static function () {
    $status = opcache_get_status(false);
    return response()->json($status['jit'] ?? ['enabled'=>false,'on'=>false,'buffer_size'=>0]);
});
for($i=0;$i<4992;$i++){
    Route::get('/fixture-'.$i,static fn()=>response()->json(['ok'=>true]));
}
