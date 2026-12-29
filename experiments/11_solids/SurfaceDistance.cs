// Reads two flat binary arrays (triangles and sample points). Outputs distance & face index.
// Used only after locking the reconstructed patches. No ICP or transform refinement.
using System;
using System.IO;
struct Vec {
    public double x,y,z;
    public Vec(double a,double b,double c){x=a;y=b;z=c;}
    public Vec(BinaryReader r){x=r.ReadDouble();y=r.ReadDouble();z=r.ReadDouble();}
    public double Get(int k){return k==0?x:k==1?y:z;}
    public static Vec operator -(Vec a,Vec b){return new Vec(a.x-b.x,a.y-b.y,a.z-b.z);}
    public static double Dot(Vec a,Vec b){return a.x*b.x+a.y*b.y+a.z*b.z;}
    public static Vec Cross(Vec a,Vec b){return new Vec(a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x);}
    public double Length2(){return Dot(this,this);}
}
struct Face {
    public Vec a,b,c,mid;
    public Face(BinaryReader r){
        a=new Vec(r); b=new Vec(r); c=new Vec(r);
        mid=new Vec((a.x+b.x+c.x)/3,(a.y+b.y+c.y)/3,(a.z+b.z+c.z)/3);
    }
    static double Edge(Vec p,Vec u){
        double l=u.Length2();
        double t=l>0?Math.Max(0,Math.Min(1,Vec.Dot(u,p)/l)):0;
        Vec q=new Vec(p.x-t*u.x,p.y-t*u.y,p.z-t*u.z);return q.Length2();
    }
    public double D2(Vec p){
        Vec u=b-a,v=c-a,r=p-a,n=Vec.Cross(u,v);
        double w1=Vec.Dot(Vec.Cross(r,v),n),w2=Vec.Dot(Vec.Cross(u,r),n),den=n.Length2();
        if(den>0 && w1>=0 && w2>=0 && w1+w2<=den){
            double d=Vec.Dot(r,n);return d*d/den;
        }
        return Math.Min(Edge(r,u),Math.Min(Edge(r,v),Edge(p-b,c-b)));
    }
}
class Node {
    public static Face[] faces;
    static int[] order;
    int lo,hi;
    Vec min,max;
    Node left,right;
    void Grow(Vec v){
        min.x=Math.Min(min.x,v.x);min.y=Math.Min(min.y,v.y);min.z=Math.Min(min.z,v.z);
        max.x=Math.Max(max.x,v.x);max.y=Math.Max(max.y,v.y);max.z=Math.Max(max.z,v.z);
    }
    static void Partition(int i,int j,int k,int dim){
        while(i<j) {
            double pivot=faces[order[(i+j)/2]].mid.Get(dim);
            int a=i,b=j;
            while(a<=b) {
                while(faces[order[a]].mid.Get(dim)<pivot)a++;
                while(faces[order[b]].mid.Get(dim)>pivot)b--;
                if(a<=b){int tmp=order[a];order[a]=order[b];order[b]=tmp;a++;b--;}
            }
            if(k<=b)j=b;else if(k>=a)i=a;else break;
        }
    }
    public Node(int start,int stop){
        lo=start;hi=stop;min=max=faces[order[lo]].a;
        for(int i=lo;i<hi;i++){Face f=faces[order[i]];Grow(f.a);Grow(f.b);Grow(f.c);}
        if(hi-lo>8){
            Vec u=max-min;int dim=u.x>=u.y&&u.x>=u.z?0:(u.y>=u.z?1:2);
            int k=(lo+hi)/2;
            Partition(lo,hi-1,k,dim);
            left=new Node(lo,k);right=new Node(k,hi);
        }
    }
    double Bound(Vec p){
        double x=Math.Max(0,Math.Max(p.x-max.x,min.x-p.x));
        double y=Math.Max(0,Math.Max(p.y-max.y,min.y-p.y));
        double z=Math.Max(0,Math.Max(p.z-max.z,min.z-p.z));
        return x*x+y*y+z*z;
    }
    void Query(Vec p,ref double d,ref int id){
        if(left==null){
            for(int i=lo;i<hi;i++){
                int j=order[i];double a=faces[j].D2(p);
                if(a<d){d=a;id=j;}
            }
        }else{
            double a=left.Bound(p),b=right.Bound(p);
            if(a<=b){if(a<=d)left.Query(p,ref d,ref id);if(b<=d)right.Query(p,ref d,ref id);}
            else{if(b<=d)right.Query(p,ref d,ref id);if(a<=d)left.Query(p,ref d,ref id);}
        }
    }
    public static void Main(){
        using(BinaryReader r=new BinaryReader(Console.OpenStandardInput()))
        using(BinaryWriter w=new BinaryWriter(Console.OpenStandardOutput())){
            int n=r.ReadInt32(),m=r.ReadInt32();
            if(n<1 || m<0)throw new InvalidDataException();
            faces=new Face[n];order=new int[n];
            for(int i=0;i<n;i++){faces[i]=new Face(r);order[i]=i;}
            Node root=new Node(0,n);
            for(int i=0;i<m;i++){
                Vec p=new Vec(r);double d=double.PositiveInfinity;int id=-1;
                root.Query(p,ref d,ref id);
                w.Write(Math.Sqrt(d));w.Write(id);
            }
        }
    }
}
