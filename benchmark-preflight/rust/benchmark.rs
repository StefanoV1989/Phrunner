use laravel::prelude::*;
use laravel::http::{Next, Request, Response, middleware};
use laravel::model::{BelongsTo, BelongsToMany, model};
use laravel::db;
use std::hint::black_box;
use std::sync::atomic::{AtomicI64,Ordering};
#[model(table = "users_types")]
pub struct UserType { pub id:u32, pub user_type:String }
#[model(table = "roles")]
pub struct Role { pub id:u32, pub role_name:String }
#[model(table = "users")]
pub struct User {
    pub id:u64, pub user_type_id:u32, pub name:Option<String>, pub email:Option<String>,
    #[belongs_to(foreign_key = "user_type_id")]
    pub user_type:BelongsTo<UserType>,
    #[belongs_to_many(table = "users_roles", foreign_join_key = "user_id", related_join_key = "role_id")]
    pub roles:BelongsToMany<Role>,
}
fn json_body(body:impl IntoResponse)->Response {
    body.into_response().with_header("content-type","application/json; charset=utf-8")
}
async fn ok()->Response {json_body(r#"{"ok":true}"#)}
async fn dynamic(Params(id):Params<u64>)->Response {json_body(id.to_string())}
#[middleware]
async fn noop_one(request:Request,next:Next)->Response{next.run(request).await}
#[middleware]
async fn noop_two(request:Request,next:Next)->Response{next.run(request).await}
#[middleware]
async fn noop_three(request:Request,next:Next)->Response{next.run(request).await}
async fn user()->laravel::Result<Response>{
    let row=User::query().filter(User::id.eq(1_u64)).with((User::roles,User::user_type)).first_or_fail().await?;
    let id=row.id;black_box(row);
    Ok(json_body(format!(r#"{{"ok":true,"id":{id}}}"#)))
}
async fn search()->laravel::Result<Response>{
    let rows=User::query().filter(User::name.like("%a%")).limit(25).with((User::roles,User::user_type)).get().await?;
    let count=rows.len();black_box(rows);
    Ok(json_body(format!(r#"{{"ok":true,"count":{count}}}"#)))
}
static NEXT_ID:AtomicI64=AtomicI64::new(1);
async fn crud()->laravel::Result<Response>{
    let id=NEXT_ID.fetch_add(1,Ordering::Relaxed);
    db::transaction(async |tx| {
        db::query!(tx,"INSERT INTO bench_writes (id, value) VALUES ({id}, 1)").insert().await?;
        let rows=db::query!(tx,"SELECT value FROM bench_writes WHERE id = {id}").select().await?;
        assert_eq!(rows.len(),1);
        let value:i32=rows[0].try_get("value")?;
        assert_eq!(value,1);
        db::query!(tx,"UPDATE bench_writes SET value = 2 WHERE id = {id}").update().await?;
        db::query!(tx,"DELETE FROM bench_writes WHERE id = {id}").delete().await?;
        Ok(())
    }).await?;
    Ok(json_body(r#"{"ok":true}"#))
}
pub fn routes(route:&mut Router){
    route.get("/ping",ok);
    route.get("/route/{id}",dynamic);
    route.get("/middleware",ok).middleware(noop_one).middleware(noop_two).middleware(noop_three);
    route.get("/user",user);route.get("/search",search);route.post("/crud",crud);
    for i in 0..4994{route.get(format!("/fixture-{i}").as_str(),ok);}
}
