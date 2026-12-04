<?php
namespace App\Models;
use Illuminate\Database\Eloquent\Model;
class BenchUser extends Model {
    protected $table = 'users';
    public $timestamps = false;
    public function userType() { return $this->belongsTo(BenchType::class,'user_type_id'); }
    public function roles() { return $this->belongsToMany(BenchRole::class,'users_roles','user_id','role_id'); }
}
