import ProjectsList from '@/components/ProjectsList'
import { PageHeader } from '@/components/ui'

export default function Projects() {
  return (
    <div className="space-y-5">
      <PageHeader title="Recent Projects" description="Every analysis you have run is saved on this computer. Open one to carry on where you left off, without uploading the file again." />
      <ProjectsList variant="page" />
    </div>
  )
}
