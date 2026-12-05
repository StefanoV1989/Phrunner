use laravel::foundation::ApplicationBuilder;
use laravel::Application;
#[path = "benchmark.rs"]
mod benchmark;
pub fn configure() -> ApplicationBuilder {
    Application::configure().with_routing(|routing, _| {
        routing.routes(benchmark::routes);
    })
}
pub fn create() -> Application { configure().create() }
