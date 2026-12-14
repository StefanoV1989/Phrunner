<?php
declare(strict_types=1);
use Illuminate\Database\Eloquent\Model;
final class FixtureDatabaseAuthor extends Model
{
    protected $table='phrunner_bench_authors';
    public $timestamps=false;
}
