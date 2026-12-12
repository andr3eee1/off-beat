import UploadForm from "@/components/UploadForm";

export default function Home() {
  return (
    <main className="page">
      <header className="hero">
        <h1>Off Beat</h1>
        <p>Drop a track and a few photos. Get 10+ beat-synced vertical clips, captions and a posting plan.</p>
      </header>
      <UploadForm />
    </main>
  );
}
