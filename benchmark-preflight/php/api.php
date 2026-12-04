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
for($i=0;$i<4994;$i++){
    Route::get('/fixture-'.$i,static fn()=>response()->json(['ok'=>true]));
}
